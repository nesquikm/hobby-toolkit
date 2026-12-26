// SPDX-License-Identifier: GPL-3.0-or-later
// Part of the OSD harness of fpv-toolkit. Contains values and short passages adapted from Betaflight,
// (c) the Cleanflight and Betaflight contributors, https://github.com/betaflight/betaflight. Changed for this harness in 2026.
// Free software without any warranty, under the GNU General Public License version 3 or later: see LICENSE in this folder.

// Runs the real Betaflight OSD on a computer. Everything in this file is the world around it: fake sensors,
// a fake clock, a fake radio and a fake serial port. Nothing here decides what the OSD draws.
// Commands come in on stdin, one per line; results go out as JSON lines. osd.py drives it.
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "platform.h"

#include "blackbox/blackbox.h"
#include "build/debug.h"
#include "common/axis.h"
#include "common/maths.h"
#include "common/vector.h"
#include "config/config.h"
#include "config/feature.h"
#include "drivers/display.h"
#include "drivers/dshot.h"
#include "drivers/dshot_command.h"
#include "drivers/flash/flash.h"
#include "drivers/osd.h"
#include "drivers/sdcard.h"
#include "drivers/vtx_common.h"
#include "fc/controlrate_profile.h"
#include "fc/core.h"
#include "fc/rc_adjustments.h"
#include "fc/rc_controls.h"
#include "fc/rc_modes.h"
#include "fc/runtime_config.h"
#include "fc/stats.h"
#include "flight/failsafe.h"
#include "flight/imu.h"
#include "flight/mixer.h"
#include "flight/mixer_init.h"
#include "flight/pid.h"
#include "io/beeper.h"
#include "io/displayport_msp.h"
#include "io/flashfs.h"
#include "io/gps.h"
#include "io/serial.h"
#include "io/vtx.h"
#include "msp/msp_box.h"
#include "msp/msp_protocol.h"
#include "msp/msp_serial.h"
#include "osd/osd.h"
#include "osd/osd_elements.h"
#include "pg/pg.h"
#include "pg/pg_ids.h"
#include "pg/motor.h"
#include "pg/displayport_profiles.h"
#include "pg/rx.h"
#include "pg/vcd.h"
#include "rx/rc_stats.h"
#include "rx/rx.h"
#include "sensors/acceleration.h"
#include "sensors/barometer.h"
#include "sensors/battery.h"
#include "sensors/current.h"
#include "sensors/esc_sensor.h"
#include "sensors/gyro.h"
#include "sensors/rangefinder.h"
#include "sensors/sensors.h"
#include "sensors/voltage.h"

const char *harnessCli(char *line);
const char *harnessElementName(int item);

// ---- the simulated quad -----------------------------------------------------------------------------------------

static struct {
    timeUs_t now;
    float volts, amps, mah;         // battery side
    float rollDeg, pitchDeg, yawDeg; // right-wing-down and nose-down are positive, as in Betaflight
    float g;
    float lq, rssiDbm, rsnr, rfMode;
    float chan[MAX_SUPPORTED_RC_CHANNEL_COUNT]; // microseconds
    float motorRpm;
    float failsafe;
    float txMw;
    float flashPct;
    float coreTemp;
    float altM, sats, speedKmh, homeM, homeDeg, flownM;
    bool homeSet;
    bool cameraPal;
    bool crashFlip;
    unsigned long long mspBytes;
} sim;

acc_t acc;
gyro_t gyro;
attitudeEulerAngles_t attitude;
matrix33_t rMat;
float rcData[MAX_SUPPORTED_RC_CHANNEL_COUNT];
float motor[MAX_SUPPORTED_MOTORS];
mixerRuntime_t mixerRuntime;
pidProfile_t *currentPidProfile;
linkQualitySource_e linkQualitySource = LQ_SOURCE_RX_PROTOCOL_CRSF;
bool useDshotTelemetry;
#ifdef USE_DSHOT_TELEMETRY
dshotTelemetryState_t dshotTelemetryState;
#endif
uint32_t SystemCoreClock = 170000000;

// ---- settings that live in files we do not build (reset values copied from those files) ---------------------------

PG_REGISTER_WITH_RESET_TEMPLATE(systemConfig_t, systemConfig, PG_SYSTEM_CONFIG, 5);
PG_RESET_TEMPLATE(systemConfig_t, systemConfig, .task_statistics = true, .powerOnArmingGraceTime = 5);
PG_REGISTER_WITH_RESET_TEMPLATE(imuConfig_t, imuConfig, PG_IMU_CONFIG, 3);
PG_RESET_TEMPLATE(imuConfig_t, imuConfig, .imu_dcm_kp = 2500, .small_angle = 25, .imu_process_denom = 2);
PG_REGISTER(accelerometerConfig_t, accelerometerConfig, PG_ACCELEROMETER_CONFIG, 2);
PG_REGISTER_WITH_RESET_TEMPLATE(blackboxConfig_t, blackboxConfig, PG_BLACKBOX_CONFIG, 4);
#ifndef DEFAULT_BLACKBOX_DEVICE
#define DEFAULT_BLACKBOX_DEVICE BLACKBOX_DEVICE_NONE
#endif
PG_RESET_TEMPLATE(blackboxConfig_t, blackboxConfig, .sample_rate = BLACKBOX_RATE_QUARTER, .device = DEFAULT_BLACKBOX_DEVICE);
PG_REGISTER(vtxSettingsConfig_t, vtxSettingsConfig, PG_VTX_SETTINGS_CONFIG, 1);
PG_REGISTER_WITH_RESET_TEMPLATE(failsafeConfig_t, failsafeConfig, PG_FAILSAFE_CONFIG, 2);
PG_RESET_TEMPLATE(failsafeConfig_t, failsafeConfig, .failsafe_throttle = 1000, .failsafe_throttle_low_delay = 100, .failsafe_delay = 15,
    .failsafe_landing_time = 60, .failsafe_procedure = FAILSAFE_PROCEDURE_DROP_IT, .failsafe_recovery_delay = 5, .failsafe_stick_threshold = 30);
#ifdef USE_BARO
PG_REGISTER(barometerConfig_t, barometerConfig, PG_BAROMETER_CONFIG, 4); // 0 = BARO_DEFAULT: find it
#endif
PG_REGISTER_WITH_RESET_TEMPLATE(mixerConfig_t, mixerConfig, PG_MIXER_CONFIG, 2);
PG_RESET_TEMPLATE(mixerConfig_t, mixerConfig, .mixerMode = MIXER_QUADX, .mixer_type = MIXER_LEGACY,
#ifdef USE_RPM_LIMIT
    .rpm_limit_p = 25, .rpm_limit_i = 10, .rpm_limit_d = 8, .rpm_limit_value = 18000,
#endif
);
PG_REGISTER_ARRAY(pidProfile_t, PID_PROFILE_COUNT, pidProfiles, PG_PID_PROFILE, 13);

const char * const voltageMeterSourceNames[VOLTAGE_METER_COUNT] = { "NONE", "ADC", "ESC" };
const char * const currentMeterSourceNames[CURRENT_METER_COUNT] = { "NONE", "ADC", "VIRTUAL", "ESC", "MSP" };

// ---- clock --------------------------------------------------------------------------------------------------------

timeUs_t micros(void) { return sim.now; }
timeMs_t millis(void) { return sim.now / 1000; }
void schedulerIgnoreTaskExecRate(void) {}
void schedulerIgnoreTaskExecTime(void) {}
bool schedulerGetIgnoreTaskExecTime(void) { return false; }
void schedulerSetNextStateTime(timeDelta_t t) { UNUSED(t); }

// ---- battery meters (the state machine in battery.c is real) --------------------------------------------------------

static void readVolts(voltageMeter_t *m)
{
    m->displayFiltered = m->unfiltered = lrintf(sim.volts * 100);
#if defined(USE_BATTERY_VOLTAGE_SAG_COMPENSATION)
    m->sagFiltered = m->unfiltered;
#endif
}
static void readAmps(currentMeter_t *m)
{
    m->amperage = m->amperageLatest = lrintf(sim.amps * 100);
    m->mAhDrawn = lrintf(sim.mah);
}
void voltageMeterGenericInit(void) {}
void voltageMeterReset(voltageMeter_t *m) { memset(m, 0, sizeof(*m)); }
void voltageStableUpdate(voltageMeter_t *m) { UNUSED(m); }
bool voltageIsStable(voltageMeter_t *m) { UNUSED(m); return true; }
void voltageMeterADCInit(void) {}
void voltageMeterADCRefresh(void) {}
void voltageMeterADCRead(voltageSensorADC_e c, voltageMeter_t *m) { UNUSED(c); readVolts(m); }
void voltageMeterESCInit(void) {}
void voltageMeterESCRefresh(void) {}
void voltageMeterESCReadCombined(voltageMeter_t *m) { readVolts(m); }
void currentMeterReset(currentMeter_t *m) { memset(m, 0, sizeof(*m)); }
void currentMeterADCInit(void) {}
void currentMeterADCRefresh(int32_t d) { UNUSED(d); }
void currentMeterADCRead(currentMeter_t *m) { readAmps(m); }
void currentMeterESCInit(void) {}
void currentMeterESCRefresh(int32_t d) { UNUSED(d); }
void currentMeterESCReadCombined(currentMeter_t *m) { readAmps(m); }
void currentMeterVirtualInit(void) {}
void currentMeterVirtualRefresh(int32_t d, bool a, bool l, int32_t t) { UNUSED(d); UNUSED(a); UNUSED(l); UNUSED(t); }
void currentMeterVirtualRead(currentMeter_t *m) { readAmps(m); }

// ---- radio link (values as rx/crsf.c stores them) -------------------------------------------------------------------

// 0 to 100 from a link that reports it, else 0 to LINK_QUALITY_MAX_VALUE counted from missing frames
uint16_t rxGetLinkQuality(void) { return lrintf(linkQualitySource == LQ_SOURCE_NONE ? sim.lq * LINK_QUALITY_MAX_VALUE / 100 : sim.lq); }
uint16_t rxGetLinkQualityPercent(void) { return lrintf(sim.lq); }
uint8_t rxGetRfMode(void) { return lrintf(sim.rfMode); }
uint16_t rxGetUplinkTxPwrMw(void) { return lrintf(sim.txMw); }
int16_t getRssiDbm(void) { return lrintf(sim.rssiDbm); }
int16_t getRsnr(void) { return lrintf(sim.rsnr); }
int8_t getActiveAntenna(void) { return 0; }
// rx/crsf.c turns dBm into 0..1023, rx/rx.c applies the rssi_ settings and turns that into percent; both cut off
uint8_t getRssiPercent(void)
{
    uint16_t raw = (constrain(lrintf(sim.rssiDbm), -130, 0) + 130) * 1023 / 130;
    if (rxConfig()->rssi_invert) {
        raw = 1023 - raw;
    }
    raw = rxConfig()->rssi_scale / 100.0f * raw + rxConfig()->rssi_offset * (1024 / 100.0f);
    return constrain(raw * 100 / 1023, 0, 100);
}
bool isRxReceivingSignal(void) { return !sim.failsafe; }
bool failsafeIsActive(void) { return sim.failsafe != 0; }

// ---- flight state -------------------------------------------------------------------------------------------------

bool isCrashFlipModeActive(void) { return sim.crashFlip; }
bool isTryingToArm(void) { return false; }
bool isLaunchControlActive(void) { return false; }
// flight/imu.c isUpright(): tilt below small_angle. 180 is always upright.
bool isUpright(void) { return rMat.m[2][2] > cos_approx(DEGREES_TO_RADIANS(imuConfig()->small_angle)) || imuConfig()->small_angle >= 180; }
bool areMotorsRunning(void) { return ARMING_FLAG(ARMED); }
uint8_t getMotorCount(void) { return 4; }
float getMotorOutputLow(void) { return DSHOT_MIN_THROTTLE; }
float getMotorOutputHigh(void) { return DSHOT_MAX_THROTTLE; }
float mixerGetThrottle(void) { return calculateThrottlePercent() / 100.0f; }
// fc/core.c calculateThrottlePercent(), the branch without 3D motors. The firmware cuts off; this rounds, so that a
// scene's "thr 27" reads 27.
int8_t calculateThrottlePercent(void)
{
    const float mincheck = rxConfig()->mincheck;
    return lrintf(constrainf((sim.chan[THROTTLE] - mincheck) / (PWM_RANGE_MAX - mincheck), 0.0f, 1.0f) * 100);
}
throttleStatus_e calculateThrottleStatus(void) { return calculateThrottlePercent() ? THROTTLE_HIGH : THROTTLE_LOW; }
int32_t getEstimatedAltitudeCm(void) { return lrintf(sim.altM * 100); }
float getAltitudeAsl(void) { return sim.altM * 100; }
#ifdef USE_RANGEFINDER
// made up: sees the ground below 4 m only
int32_t rangefinderGetLatestAltitude(void) { return sim.altM < 4 ? lrintf(sim.altM * 100) : RANGEFINDER_OUT_OF_RANGE; }
#endif
int16_t getEstimatedVario(void) { return 0; }
int16_t getCoreTemperatureCelsius(void) { return lrintf(sim.coreTemp); }
bool pidOsdAntiGravityActive(void) { return false; }
flight_dynamics_index_t pidChirpGetChirpAxis(void) { return 0; }
uint8_t pidChirpGetRepeatCurrent(void) { return 1; }
uint8_t pidChirpGetRepeatTotal(void) { return 1; }
bool pidChirpIsFinished() { return false; }
bool pidChirpSeriesIsFinished(void) { return false; }

// ---- motors -------------------------------------------------------------------------------------------------------

float getDshotRpm(uint8_t i) { UNUSED(i); return sim.motorRpm; }
float getDshotRpmAverage(void) { return sim.motorRpm; }
float erpmToRpm(uint32_t erpm) { return erpm * 100.0f / (motorConfig()->motorPoleCount / 2.0f); }
bool getDshotSensorData(escSensorData_t *d, int i) { UNUSED(i); memset(d, 0, sizeof(*d)); return false; }
escSensorData_t *getEscSensorData(uint8_t n) { static escSensorData_t d; UNUSED(n); return &d; }
bool isMotorProtocolBidirDshot(void) { return useDshotTelemetry; }
void mixerResetRpmLimiter(void) {}
timeUs_t getLastDshotBeaconCommandTimeUs(void) { return 0; }

// ---- GPS ----------------------------------------------------------------------------------------------------------

#ifdef USE_GPS
// The place is invented, in the open Pacific, and chosen to be as wide on the screen as a coordinate gets.
gpsSolutionData_t gpsSol = { .llh = { .lat = 123456789, .lon = -1234567890 } };
uint16_t GPS_distanceToHome;
uint32_t GPS_distanceToHomeCm;
int16_t GPS_directionToHome;
uint32_t GPS_distanceFlownInCm;
bool gpsIsHealthy(void) { return sensors(SENSOR_GPS); }

// io/gps.c: a fix, then a home point set by arming with a fix
static void updateGps(void)
{
    if (!featureIsEnabled(FEATURE_GPS)) {
        return;
    }
    sensorsSet(SENSOR_GPS);
    gpsSol.numSat = lrintf(sim.sats);
    gpsSol.dop.pdop = 140;
    gpsSol.groundSpeed = gpsSol.speed3d = lrintf(sim.speedKmh / 0.036f); // cm/s
    if (gpsSol.numSat >= GPS_MIN_SAT_COUNT) {
        ENABLE_STATE(GPS_FIX);
        ENABLE_STATE(GPS_FIX_EVER);
    } else {
        DISABLE_STATE(GPS_FIX);
    }
    if (sim.homeSet) {
        ENABLE_STATE(GPS_FIX_HOME);
    }
    GPS_distanceToHome = lrintf(sim.homeM);
    GPS_distanceToHomeCm = lrintf(sim.homeM * 100);
    GPS_directionToHome = lrintf(sim.homeDeg * 10);
    GPS_distanceFlownInCm = lrintf(sim.flownM * 100);
}
#endif
#ifdef USE_GPS_RESCUE
// flight/gps_rescue_multirotor.c. Here a rescue is ready as soon as there is a fix and a home point; the real one checks more.
bool gpsRescueIsConfigured(void) { return failsafeConfig()->failsafe_procedure == FAILSAFE_PROCEDURE_GPS_RESCUE || isModeActivationConditionPresent(BOXGPSRESCUE); }
bool gpsRescueIsAvailable(void) { return STATE(GPS_FIX) && STATE(GPS_FIX_HOME); }
bool gpsRescueIsOK(void) { return true; }
bool gpsRescueIsHeadingOK(void) { return true; }
#endif
#ifdef USE_POSITION_HOLD
bool posHoldReady(void) { return STATE(GPS_FIX); }
bool posHoldFailure(void) { return false; }
#endif

// ---- things with no effect on these screens -------------------------------------------------------------------------

void pinioBoxTaskControl(void) {}
void beeper(beeperMode_e m) { UNUSED(m); }
void beeperConfirmationBeeps(uint8_t n) { UNUSED(n); }
// blackbox_io.c: -1 for a flash chip, the number of the newest file for a card
int32_t blackboxGetLogNumber(void) { return blackboxConfig()->device == BLACKBOX_DEVICE_SDCARD ? 12 : -1; }
void blackboxLogEvent(FlightLogEvent e, union flightLogEventData_u *d) { UNUSED(e); UNUSED(d); }
bool isBlackboxDeviceFull(void) { return sim.flashPct >= 100; }
bool isBlackboxDeviceWorking(void) { return blackboxConfig()->device == BLACKBOX_DEVICE_FLASH || blackboxConfig()->device == BLACKBOX_DEVICE_SDCARD; }
#ifdef USE_SDCARD
// a made-up 4 GB card (the free space is a 32-bit number of bytes); "flash_pct" sets how full it is
const sdcardMetadata_t *sdcard_getMetadata(void)
{
    static const sdcardMetadata_t m = { .numBlocks = 8000000 };
    return &m;
}
uint32_t afatfs_getContiguousFreeSpace(void) { return (uint32_t)(4000 * (1 - constrainf(sim.flashPct, 0, 100) / 100)) * 1024000u; }
#endif
#ifdef USE_FLASHFS
// a made-up 16 MB chip; "flash_pct" sets how full it is
const flashGeometry_t *flashGetGeometry(void)
{
    static const flashGeometry_t g = { .sectors = 256, .pageSize = 256, .sectorSize = 65536, .totalSize = 16777216, .pagesPerSector = 256 };
    return &g;
}
flashPartition_t *flashPartitionFindByType(flashPartitionType_e t)
{
    static flashPartition_t p = { .type = FLASH_PARTITION_TYPE_FLASHFS, .startSector = 0, .endSector = 255 };
    UNUSED(t);
    return &p;
}
uint32_t flashfsGetOffset(void) { return ceilf(16384 * sim.flashPct / 100) * 1024; }
#endif
bool cmsDisplayPortRegister(displayPort_t *p) { UNUSED(p); return true; }
const char *osdCustomTextGet(void) { return ""; }
void changePidProfileFromCellCount(uint8_t n) { UNUSED(n); }
void applySimplifiedTuningPids(pidProfile_t *p) { UNUSED(p); }
void pidInitConfig(const pidProfile_t *p) { UNUSED(p); }
void initRcProcessing(void) {}
void parseRcChannels(const char *in, rxConfig_t *c) { UNUSED(in); UNUSED(c); }
void setConfigDirty(void) {}
bool isConfigDirty(void) { return false; }
void writeEEPROM(void) {}
void resetConfig(void) { pgResetAll(); }
void dispatchEnable(void) {}
void dispatchAdd(struct dispatchEntry_s *e, int d) { UNUSED(e); UNUSED(d); }
uint8_t getLedBrightness(void) { return 0; }
uint8_t getLedProfile(void) { return 0; }
void setLedBrightness(uint8_t b) { UNUSED(b); }
void setLedProfile(uint8_t p) { UNUSED(p); }
void serialWriteBufBlockingShim(void *p, const uint8_t *d, int n) { UNUSED(p); UNUSED(d); UNUSED(n); }
vtxDevice_t *vtxCommonDevice(void) { return NULL; }
bool vtxCommonGetPowerIndex(const vtxDevice_t *d, uint8_t *i) { UNUSED(d); UNUSED(i); return false; }
bool vtxCommonGetStatus(const vtxDevice_t *d, unsigned *s) { UNUSED(d); UNUSED(s); return false; }
void vtxCommonLookupBandChan(const vtxDevice_t *d, uint16_t f, uint8_t *b, uint8_t *c) { UNUSED(d); UNUSED(f); *b = *c = 0; }
char vtxCommonLookupBandLetter(const vtxDevice_t *d, int b) { UNUSED(d); UNUSED(b); return '?'; }
const char *vtxCommonLookupChannelName(const vtxDevice_t *d, int c) { UNUSED(d); UNUSED(c); return "?"; }
const char *vtxCommonLookupPowerName(const vtxDevice_t *d, int i) { UNUSED(d); UNUSED(i); return "?"; }

// ---- profiles (config.c versions also re-run PID maths we do not have) ----------------------------------------------

uint8_t getCurrentPidProfileIndex(void) { return systemConfig()->pidProfileIndex; }
uint8_t getCurrentControlRateProfileIndex(void) { return systemConfig()->activeRateProfile; }
uint8_t getCurrentBatteryProfileIndex(void) { return systemConfig()->activeBatteryProfile; }
void changePidProfile(uint8_t i)
{
    systemConfigMutable()->pidProfileIndex = i;
    currentPidProfile = pidProfilesMutable(i);
}

// ---- the goggles' end of the wire: MSP DisplayPort ------------------------------------------------------------------

#define MAX_ROWS 64
#define MAX_COLS 64
static uint8_t work[MAX_ROWS][MAX_COLS], workAttr[MAX_ROWS][MAX_COLS];
static bool dumping;
static unsigned long long lastFrameBytes;
static int clipped;
static bool started;

uint32_t mspSerialTxBytesFree(void) { return 1024; }

static void emitFrame(void)
{
    const int rows = osdConfig()->canvas_rows, cols = osdConfig()->canvas_cols;
    printf("{\"frame\":%llu,\"bytes\":%llu,\"clipped\":%d,\"rows\":[", (unsigned long long)sim.now, sim.mspBytes - lastFrameBytes, clipped);
    for (int r = 0; r < rows; r++) {
        printf("%s\"", r ? "," : "");
        for (int c = 0; c < cols; c++) {
            printf("%02x%02x", work[r][c], workAttr[r][c]);
        }
        printf("\"");
    }
    printf("]}\n");
}

int mspSerialPush(serialPortIdentifier_e port, uint8_t cmd, uint8_t *data, int len, mspDirection_e dir, mspVersion_e v)
{
    UNUSED(port); UNUSED(dir); UNUSED(v);
    sim.mspBytes += len + 6; // MSP v1: "$M>" + length + command + checksum
    if (cmd != MSP_DISPLAYPORT || len < 1) {
        return len + 6;
    }
    switch (data[0]) {
    case 2: // clear
        memset(work, 0, sizeof(work));
        memset(workAttr, 0, sizeof(workAttr));
        clipped = 0;
        break;
    case 3: // write string: row, column, attribute, characters
        for (int i = 4; i < len; i++) {
            const int c = data[2] + i - 4;
            if (data[1] < osdConfig()->canvas_rows && c < osdConfig()->canvas_cols) {
                work[data[1]][c] = data[i];
                workAttr[data[1]][c] = data[3];
            } else if (data[i] != ' ') {
                clipped++;
            }
        }
        break;
    case 4: // draw
        if (dumping) {
            emitFrame();
        }
        lastFrameBytes = sim.mspBytes;
        break;
    }
    return len + 6;
}

// ---- the parts of the main loop that matter here --------------------------------------------------------------------

static void updateWorld(void)
{
    for (int i = 0; i < MAX_SUPPORTED_RC_CHANNEL_COUNT; i++) {
#ifdef NORMALISED_RANGE_MIN
        rcData[i] = rcUsToNorm(sim.chan[i]); // 2026.12: -1 to 1
#else
        rcData[i] = sim.chan[i]; // 2026.6: microseconds
#endif
    }
    const float r = DEGREES_TO_RADIANS(sim.rollDeg), p = DEGREES_TO_RADIANS(sim.pitchDeg);
    attitude.values.roll = lrintf(sim.rollDeg * 10);
    attitude.values.pitch = lrintf(sim.pitchDeg * 10);
    attitude.values.yaw = lrintf(sim.yawDeg * 10);
    rMat.m[2][0] = -sinf(p);
    rMat.m[2][1] = cosf(p) * sinf(r);
    rMat.m[2][2] = cosf(p) * cosf(r);
    acc.accMagnitude = sim.g;
    for (int i = 0; i < 4; i++) {
        motor[i] = ARMING_FLAG(ARMED) ? 300 : 0;
    }

#ifdef USE_GPS
    updateGps();
#endif

    updateActivatedModes();
    processRcAdjustments(currentControlRateProfile);

    // fc/core.c tryArm() and disarm(), without the safety checks. The turtle switch counts only if it is on when arming,
    // and letting go of it while armed disarms until the arm switch has been off.
    static bool rearmBlocked;
    const bool armSwitch = IS_RC_MODE_ACTIVE(BOXARM);
    if (!armSwitch) {
        rearmBlocked = false;
    }
    if (armSwitch && !rearmBlocked && !ARMING_FLAG(ARMED)) {
        osdSuppressStats(false);
        sim.homeSet = STATE(GPS_FIX);
        sim.crashFlip = IS_RC_MODE_ACTIVE(BOXCRASHFLIP);
        ENABLE_ARMING_FLAG(ARMED);
#ifdef USE_RC_STATS
        NotifyRcStatsArming();
#endif
#ifdef USE_PERSISTENT_STATS
        statsOnArm();
#endif
    } else if (ARMING_FLAG(ARMED) && (!armSwitch || (sim.crashFlip && !IS_RC_MODE_ACTIVE(BOXCRASHFLIP)))) {
        rearmBlocked = armSwitch;
        if (!sim.crashFlip) {
            ENABLE_ARMING_FLAG(WAS_EVER_ARMED);
        }
        DISABLE_ARMING_FLAG(ARMED);
        if (IS_RC_MODE_ACTIVE(BOXCRASHFLIP)) {
            osdSuppressStats(true);
        }
#ifdef USE_PERSISTENT_STATS
        if (!sim.crashFlip) {
            statsOnDisarm();
        }
#endif
        sim.crashFlip = false;
    }
    flightModeFlags = 0;
    if (sim.failsafe) {
        flightModeFlags |= FAILSAFE_MODE;
    } else if (IS_RC_MODE_ACTIVE(BOXANGLE)) {
        flightModeFlags |= ANGLE_MODE;
    } else if (IS_RC_MODE_ACTIVE(BOXHORIZON)) {
        flightModeFlags |= HORIZON_MODE;
    }
#ifdef USE_CHIRP
    if (IS_RC_MODE_ACTIVE(BOXCHIRP) && !sim.failsafe) {
        flightModeFlags |= CHIRP_MODE;
    }
#endif

#ifdef USE_RC_STATS
    rcStatsUpdate(sim.now);
#endif

    batteryUpdateVoltage(sim.now);
    if (!ARMING_FLAG(ARMED)) { // fc/tasks.c: a pack is only looked for while disarmed
        batteryUpdatePresence();
    }
    batteryUpdateStates(sim.now);
    batteryUpdateCurrentMeter(sim.now);
}

static void start(void);

static void run(double seconds)
{
    if (!started) { // the pack and the switches are as the scene set them when the quad powers up
        start();
    }
    const timeUs_t end = sim.now + (timeUs_t)(seconds * 1e6);
    timeUs_t nextWorld = sim.now;
    while (cmpTimeUs(sim.now, end) < 0) {
        if (cmpTimeUs(sim.now, nextWorld) >= 0) {
            updateWorld();
            nextWorld = sim.now + 10000;
        }
        while (osdUpdateCheck(sim.now, 0)) {
            osdUpdate(sim.now);
            sim.now += 20;
        }
        sim.now += 1000;
    }
}

// config/config.c validateAndFixConfig(), the two parts that touch these screens. The quad does this at every boot.
static void fixConfig(void)
{
    for (int i = 0; i < OSD_TIMER_COUNT; i++) {
        const uint16_t t = osdConfig()->timers[i];
        if (OSD_TIMER_SRC(t) >= OSD_TIMER_SRC_COUNT || OSD_TIMER_PRECISION(t) >= OSD_TIMER_PREC_COUNT) {
            osdConfigMutable()->timers[i] = osdTimerDefault[i];
            printf("{\"note\":\"osd_tim%d = %d is not a valid timer; the quad puts back its default when it restarts\"}\n", i + 1, t);
        }
    }
    for (int i = 0; i < BATTERY_PROFILE_COUNT; i++) {
        batteryProfile_t *p = batteryProfilesMutable(i);
        if (p->vbatmincellvoltage >= p->vbatmaxcellvoltage || p->vbatwarningcellvoltage < p->vbatmincellvoltage
            || p->vbatwarningcellvoltage > p->vbatmaxcellvoltage || p->vbatfullcellvoltage < p->vbatwarningcellvoltage
            || p->vbatfullcellvoltage > p->vbatmaxcellvoltage) {
            p->vbatmincellvoltage = VBAT_CELL_VOLTAGE_DEFAULT_MIN;
            p->vbatmaxcellvoltage = VBAT_CELL_VOLTAGE_DEFAULT_MAX;
            p->vbatwarningcellvoltage = 350;
            p->vbatfullcellvoltage = 410;
            printf("{\"note\":\"the cell voltages of battery_profile %d contradict each other; the quad resets all four when it restarts\"}\n", i);
        }
    }
}

// An analog OSD chip shows the same characters on a 30-column grid. The MSP driver has the same grid for analog video, so it
// stands in for the chip; only the row and column corrections are kept apart, one pair per driver.
static void prepareAnalog(void)
{
    if (vcdProfile()->video_system == VIDEO_SYSTEM_HD) {
        return;
    }
    if (vcdProfile()->video_system == VIDEO_SYSTEM_AUTO && sim.cameraPal) {
        vcdProfileMutable()->video_system = VIDEO_SYSTEM_PAL;
    }
#ifdef USE_MAX7456
    if (osdConfig()->displayPortDevice == OSD_DISPLAYPORT_DEVICE_AUTO || osdConfig()->displayPortDevice == OSD_DISPLAYPORT_DEVICE_MAX7456) {
        displayPortProfileMspMutable()->rowAdjust = displayPortProfileMax7456()->rowAdjust;
        displayPortProfileMspMutable()->colAdjust = displayPortProfileMax7456()->colAdjust;
    }
#endif
}

static void start(void)
{
    started = true;
    featureInit();
    fixConfig();
    changePidProfile(systemConfig()->pidProfileIndex);
    loadControlRateProfile();
    sensorsSet(SENSOR_GYRO);
    if (accelerometerConfig()->acc_hardware != 1) { // 1 = NONE
        sensorsSet(SENSOR_ACC);
    }
#ifdef USE_BARO
    if (barometerConfig()->baro_hardware != BARO_NONE) {
        sensorsSet(SENSOR_BARO);
    }
#endif
    // rx/crsf.c, ghst.c, mavlink.c and expresslrs.c each name themselves as the source; every other receiver leaves it at none
    switch (rxConfig()->serialrx_provider) {
    case SERIALRX_CRSF: linkQualitySource = LQ_SOURCE_RX_PROTOCOL_CRSF; break;
    case SERIALRX_GHST: linkQualitySource = LQ_SOURCE_RX_PROTOCOL_GHST; break;
    case SERIALRX_MAVLINK: linkQualitySource = LQ_SOURCE_RX_PROTOCOL_MAVLINK; break;
    default: linkQualitySource = LQ_SOURCE_NONE;
    }
    if (featureIsConfigured(FEATURE_RX_SPI)) {
        linkQualitySource = LQ_SOURCE_RX_PROTOCOL_CRSF;
    }
    useDshotTelemetry = motorConfig()->dev.useDshotTelemetry;
    analyzeModeActivationConditions();
    batteryInit();
    updateWorld();
    prepareAnalog();
    osdInit(displayPortMspInit(), OSD_DISPLAYPORT_DEVICE_MSP);
}

static void jsonText(const char *s)
{
    putchar('"');
    for (; *s; s++) {
        if (*s == '"' || *s == '\\') {
            printf("\\%c", *s);
        } else if (*s == '\n') {
            printf("\\n");
        } else if ((unsigned char)*s >= 32) {
            putchar(*s);
        }
    }
    putchar('"');
}

static void layout(void)
{
    // PEAK FFT needs the dynamic notch, which Betaflight leaves out of every computer build
    printf("{\"layout\":{\"osd\":%s,\"rows\":%d,\"cols\":%d,\"video\":%d,\"gps\":%s,\"profile\":%d,\"stats\":%u,\"peak_fft\":%s,\"elements\":[", featureIsConfigured(FEATURE_OSD) ? "true" : "false", osdConfig()->canvas_rows,
        osdConfig()->canvas_cols, vcdProfile()->video_system, featureIsConfigured(FEATURE_GPS) ? "true" : "false", getCurrentOsdProfileIndex(), (unsigned)osdConfig()->enabled_stats,
        osdStatGetState(OSD_STAT_MAX_FFT) ? "true" : "false");
    for (int i = 0; i < OSD_ITEM_COUNT; i++) {
        const uint16_t v = osdElementConfig()->item_pos[i];
        printf("%s[\"%s\",%d,%d,%d]", i ? "," : "", harnessElementName(i), OSD_X(v), OSD_Y(v), (v >> 11) & 7);
    }
    printf("]}}\n");
}

// Hide every element but one, to learn which cells it really uses.
static void only(int item)
{
    for (int i = 0; i < OSD_ITEM_COUNT; i++) {
        if (i != item) {
            osdElementConfigMutable()->item_pos[i] &= ~(7 << 11);
        }
    }
}

int main(void)
{
    static const struct { const char *name; float *value; } knobs[] = {
        { "volts", &sim.volts }, { "amps", &sim.amps }, { "mah", &sim.mah },
        { "roll", &sim.rollDeg }, { "pitch", &sim.pitchDeg }, { "yaw", &sim.yawDeg }, { "g", &sim.g },
        { "lq", &sim.lq }, { "rssi_dbm", &sim.rssiDbm }, { "rsnr", &sim.rsnr }, { "rf_mode", &sim.rfMode },
        { "tx_mw", &sim.txMw }, { "motor_rpm", &sim.motorRpm }, { "failsafe", &sim.failsafe },
        { "flash_pct", &sim.flashPct }, { "core_temp", &sim.coreTemp },
        { "alt_m", &sim.altM }, { "sats", &sim.sats }, { "speed_kmh", &sim.speedKmh }, { "home_m", &sim.homeM },
        { "home_deg", &sim.homeDeg }, { "flown_m", &sim.flownM },
    };
    sim.now = 1000000;
    sim.volts = 4.2f;
    sim.g = 1;
    sim.lq = 100;
    sim.rssiDbm = -40;
    sim.rsnr = 10;
    sim.coreTemp = 45;
    for (int i = 0; i < MAX_SUPPORTED_RC_CHANNEL_COUNT; i++) {
        sim.chan[i] = i == THROTTLE || i > 3 ? 1000 : 1500;
    }
    pgResetAll();
    changePidProfile(0);
    loadControlRateProfile();

    char line[512];
    while (fgets(line, sizeof(line), stdin)) {
        line[strcspn(line, "\r\n")] = 0;
        char name[32];
        double x;
        int n;
        if (strncmp(line, "cli ", 4) == 0) {
            const char *answer = harnessCli(line + 4);
            printf("{\"cli\":");
            jsonText(answer ? answer : "");
            printf(",\"handled\":%s}\n", answer ? "true" : "false");
        } else if (sscanf(line, "expect %d %lf", &n, &x) == 2) { // is this mode (permanent id) really on or off now?
            const box_t *box = findBoxByPermanentId(n);
            if (box && IS_RC_MODE_ACTIVE(box->boxId) != (x != 0)) {
                printf("{\"note\":\"the switch did not turn %s %s\"}\n", box->boxName, x ? "on" : "off");
            }
        } else if (strcmp(line, "camera pal") == 0) { // what an analog chip on AUTO would find out by itself
            sim.cameraPal = true;
        } else if (sscanf(line, "canvas %d %lf", &n, &x) == 2 && n > 0 && n < MAX_COLS && x > 0 && x < MAX_ROWS) {
            osdConfigMutable()->canvas_cols = n; // digital goggles tell the quad their grid (MSP_SET_OSD_CANVAS)
            osdConfigMutable()->canvas_rows = x;
        } else if (strcmp(line, "layout") == 0) {
            layout();
        } else if (sscanf(line, "thr %lf", &x) == 1) { // percent, as the OSD shows it
            sim.chan[THROTTLE] = rxConfig()->mincheck + (PWM_RANGE_MAX - rxConfig()->mincheck) * x / 100;
        } else if (sscanf(line, "only %d", &n) == 1) {
            only(n);
        } else if (sscanf(line, "run %lf", &x) == 1) {
            run(x);
        } else if (sscanf(line, "grab %lf", &x) == 1) {
            dumping = true;
            run(x);
            dumping = false;
            printf("{\"done\":true}\n");
        } else if (sscanf(line, "chan %d %lf", &n, &x) == 2 && n >= 0 && n < MAX_SUPPORTED_RC_CHANNEL_COUNT) {
            sim.chan[n] = x;
        } else if (sscanf(line, "set %31s %lf", name, &x) == 2) {
            bool found = false;
            for (unsigned i = 0; i < ARRAYLEN(knobs); i++) {
                if (strcmp(name, knobs[i].name) == 0) {
                    *knobs[i].value = x;
                    found = true;
                }
            }
            if (!found) {
                fprintf(stderr, "unknown value: %s\n", name);
                return 2;
            }
        } else if (line[0]) {
            fprintf(stderr, "unknown command: %s\n", line);
            return 2;
        }
        fflush(stdout);
    }
    return 0;
}
