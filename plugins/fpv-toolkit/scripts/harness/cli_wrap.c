// SPDX-License-Identifier: GPL-3.0-or-later
// Part of the OSD harness of fpv-toolkit. Contains values and short passages adapted from Betaflight,
// (c) the Cleanflight and Betaflight contributors, https://github.com/betaflight/betaflight. Changed for this harness in 2026.
// Free software without any warranty, under the GNU General Public License version 3 or later: see LICENSE in this folder.

// The quad's real CLI, reused so a paste is accepted or refused exactly as the quad would do it.
// cli.c keeps its commands static, so it is included whole; the linker drops everything we do not call.
#include "cli/cli.c"

static char outBuf[4096];
static size_t outLen;

static void capture(void *arg, void *data, int count)
{
    (void)arg;
    for (int i = 0; i < count && outLen < sizeof(outBuf) - 1; i++) {
        outBuf[outLen++] = ((char *)data)[i];
    }
    outBuf[outLen] = 0;
}

static void defaults(const char *cmdName, char *cmdline)
{
    UNUSED(cmdName);
    UNUSED(cmdline);
    resetConfig();
    cliPrintLine("back to the default settings");
}

static const struct {
    const char *name;
    void (*fn)(const char *cmdName, char *cmdline);
} handled[] = {
    { "set", cliSet },
    { "aux", cliAux },
    { "adjrange", cliAdjustmentRange },
    { "feature", cliFeature },
    { "defaults", defaults },
    { "profile", cliProfile },
    { "rateprofile", cliRateProfile },
    { "battery_profile", cliBatteryProfile },
};

// True for a setting that exists in the firmware but lives in a module the harness leaves out (gyro filters and so on).
static bool settingLeftOut(const char *cmdline)
{
    const char *eq = strchr(cmdline, '=');
    if (!eq || eq == cmdline) {
        return false;
    }
    const uint16_t i = cliGetSettingIndex(cmdline, getWordLength(cmdline, eq));
    return i < valueTableEntryCount && !pgFind(valueTable[i].pgn);
}

// The "osd_..._pos" setting behind an element, without prefix and suffix.
const char *harnessElementName(int item)
{
    static char name[40];
    for (unsigned i = 0; i < valueTableEntryCount; i++) {
        if (valueTable[i].pgn == PG_OSD_ELEMENT_CONFIG && valueTable[i].offset == offsetof(osdElementConfig_t, item_pos[0]) + item * sizeof(uint16_t)) {
            strncpy(name, valueTable[i].name + strlen("osd_"), sizeof(name) - 1);
            const size_t n = strlen(name);
            if (n > 4 && strcmp(name + n - 4, "_pos") == 0) {
                name[n - 4] = 0;
            }
            return name;
        }
    }
    tfp_sprintf(name, "item_%d", item);
    return name;
}

// Returns the CLI's own answer, or NULL when the line has nothing to do with the OSD.
const char *harnessCli(char *line)
{
    cliEnter(NULL, false);
    bufWriterInit(&cliWriterDesc, cliWriteBuffer, sizeof(cliWriteBuffer), capture, NULL);
    for (unsigned i = 0; i < ARRAYLEN(handled); i++) {
        const size_t n = strlen(handled[i].name);
        if (strncasecmp(line, handled[i].name, n) == 0 && (line[n] == ' ' || line[n] == 0)) {
            outLen = 0;
            outBuf[0] = 0;
            if (handled[i].fn == cliSet && settingLeftOut(skipSpace(line + n))) {
                return NULL;
            }
            if (handled[i].fn == cliSet && !strchr(line, '=')) {
                return outBuf; // only prints settings, and would trip over the modules that are left out here
            }
            handled[i].fn(handled[i].name, skipSpace(line + n));
            cliWriterFlush();
            return outBuf;
        }
    }
    return NULL;
}
