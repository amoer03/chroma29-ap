TAG_FW ?= ../../chroma29-uart-firmware
SDCC ?= sdcc
OBJCOPY ?= objcopy

CHROMA := $(TAG_FW)/Chroma_Tag_FW
SOURCES := bridge.c $(CHROMA)/soc/cc111x/radio.c $(CHROMA)/soc/cc111x/adc.c \
          $(CHROMA)/soc/cc111x/u1shared.c $(CHROMA)/soc/cc111x/sleep.c \
          $(CHROMA)/cpu/8051/asmUtil.c
OBJECTS := $(addprefix build/,$(notdir $(SOURCES:.c=.rel)))
VPATH := $(sort $(dir $(SOURCES)))

FLAGS := -mmcs51 --std-c2x --model-medium --opt-code-size --fomit-frame-pointer \
         --code-size 0x8000 --xram-loc 0xf000 --xram-size 0xda2 \
         --peep-file $(CHROMA)/cpu/8051/peep.def -DBUILD=chroma29 \
         -I$(CHROMA)/board/chroma29 -I$(CHROMA)/common -I$(CHROMA)/cpu/8051 \
         -I$(CHROMA)/soc/cc111x -I$(CHROMA)/OEPL -I$(TAG_FW)/shared

.PHONY: all
all: build/chroma29-cc1110-radio.bin

build:
	mkdir -p $@

build/%.rel: %.c uart_link.h Makefile | build
	$(SDCC) $(FLAGS) -c $< -o $@

build/chroma29-cc1110-radio.ihx: $(OBJECTS)
	$(SDCC) $(FLAGS) $^ -o $@

build/chroma29-cc1110-radio.bin: build/chroma29-cc1110-radio.ihx
	$(OBJCOPY) -I ihex -O binary --gap-fill 0xff --pad-to 0x8000 $< $@
