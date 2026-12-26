// SPDX-License-Identifier: GPL-3.0-or-later
// Part of the OSD harness of fpv-toolkit. Contains values and short passages adapted from Betaflight,
// (c) the Cleanflight and Betaflight contributors, https://github.com/betaflight/betaflight. Changed for this harness in 2026.
// Free software without any warranty, under the GNU General Public License version 3 or later: see LICENSE in this folder.

// Host "target" for the OSD harness. Betaflight's own SIMULATOR platform headers are used for the MCU side;
// this file replaces the SITL target.h because that one forces GPS, mag, baro and flight plan on and the OSD off.
// Which features exist is decided on the command line from the quad's cloud-build options (osd.py passes them).
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "common/utils.h"
#include "drivers/serial_uart_types.h"

#define TARGET_BOARD_IDENTIFIER "OSDR"
#ifndef SYSTEM_HSE_MHZ
#define SYSTEM_HSE_MHZ 0
#endif
#define DEFAULT_CPU_OVERCLOCK 0
#define DMA_RAM
#define DMA_RW_AXI
#define DMA_RAM_R
#define DMA_RAM_W
#define DMA_RAM_RW
#define DMA_DATA_ZERO_INIT
#define DMA_DATA
#define STATIC_DMA_DATA_AUTO

#define EEPROM_SIZE 32768
#define TARGET_FLASH_SIZE 512
#define FLASH_PAGE_SIZE (0x400)
#define USABLE_TIMER_CHANNEL_COUNT 0
#define DEFIO_NO_PORTS

#define U_ID_0 0
#define U_ID_1 1
#define U_ID_2 2

// Sensors, meters and flash come from the board's own config.h (fetched from betaflight/config). What follows is what
// platform/STM32/include/platform/platform.h switches on for every STM32 F4, F7, G4 and H7 board.
#define USE_RPM_FILTER
#define USE_DYN_IDLE
#define USE_DYN_NOTCH_FILTER
#define USE_ADC
#define USE_ADC_INTERNAL
#include "chip_ports.h" // the serial ports this chip has, copied from its own target.h

#undef USE_STACK_CHECK
#undef USE_SERIAL_4WAY_BLHELI_BOOTLOADER
#undef USE_RESOURCE_MGMT
#undef USE_I2C
#undef USE_SPI

extern uint32_t SystemCoreClock;

typedef enum { Mode_TEST = 0x0, Mode_Out_PP = 0x10 } GPIO_Mode;
typedef enum { RESET = 0, SET = !RESET } FlagStatus, ITStatus;
typedef enum { DISABLE = 0, ENABLE = !DISABLE } FunctionalState;
typedef enum { TEST_IRQ = 0 } IRQn_Type;
typedef struct { void *test; } DMA_TypeDef;
typedef struct { void *test; } DMA_Channel_TypeDef;
typedef struct { void *test; } DMA_InitTypeDef;

struct spiResource_s;
struct quadSpiResource_s;
struct octoSpiResource_s;
struct i2cResource_s;

#define USART1 ((usartResource_t *)0x0001)
#define USART2 ((usartResource_t *)0x0002)
#define USART3 ((usartResource_t *)0x0003)
#define USART6 ((usartResource_t *)0x0006)
#define UART4 ((usartResource_t *)0x0004)
#define UART5 ((usartResource_t *)0x0005)
#define UART7 ((usartResource_t *)0x0007)
#define UART8 ((usartResource_t *)0x0008)
