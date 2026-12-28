# Speaker and microphone

[Overview](#overview) · [Sample rates](#sample-rates) · [Amplifier](#amplifier) · [Several buffers without a gap](#several-buffers-without-a-gap) · [Both at the same time](#both-at-the-same-time) ·
[Never touched, start values](#never-touched-start-values) · [Check list](#check-list) · [For a model on the PC](#for-a-model-on-the-pc) · [Still to be measured](#still-to-be-measured)

**Speaker:** [registers](#speaker-registers) · [switching on](#speaker-switching-on) · [format](#speaker-format) · [playing a buffer](#speaker-playing-a-buffer) · [volume](#speaker-volume) ·
[stopping and switching off](#speaker-stopping-and-switching-off) · [without DMA](#speaker-without-dma)

**Microphone:** [registers](#microphone-registers) · [switching on](#microphone-switching-on) · [recording](#microphone-recording) · [format, offset, noise](#microphone-format-offset-noise) · [gain](#microphone-gain) ·
[stopping and switching off](#microphone-stopping-and-switching-off)

Timers, DMA, interrupts, cache and the system block are described in [system.md](system.md) and only used here.

## Overview

| | Speaker | Microphone | |
|---|---|---|---|
| Unit | 0xC00E0000 | analog part 0xC00D0040 to 0xC00D007F, receiver 0xC0200000 | *derived* |
| Clock | timer 4 | divider 0xD0000070 | *measured* |
| Samples | 16 bits, signed, mono or stereo | 16 bits, signed, mono, [on one of two channels](#microphone-left-or-right) | *in use / measured* |
| FIFO | 16 samples (*measured*) | there is one, size unknown | |
| DMA request and register | 0x0A, 0xC00E0004 | 0x0F, 0xC0200014 | *measured* |
| DMA control | 0x554D (units of 16 bits) | 0x698D (units of 32 bits) | *derived* |
| Interrupt | 0x38, the one of the DMA. The own ones 0x3F and 0x3E are not needed | 0x38 | *derived, in use* |
| Supply | 0xD0000064 bits 10:8 = 1 | the same | *derived* |
| What the original uses | 16 kHz mono; 44.1 kHz for MP3; videos as the file says, also stereo | 16 kHz mono | *derived, 16 kHz measured* |

- Both are switched on **once**, at the start of the program, and stay on until the camera goes off. Before and after a sound or a recording only clock, mute and DMA are switched. *derived*
- *In use* means: the running camera works this way, but the values themselves were not read.
- The page was written before the registers at 0xC00E0000 had been read on the camera. Everything about their bits is *derived* if nothing else is said. Switched on as described here, speaker and microphone work: tones of 440 and 1000 Hz at 8, 16 and 48 kHz have the right pitch and the right length (*measured; rates 7999, 15999 and 48000 per second*). Idle, they read A_CONTROL 0x384F, A_FIFO 0x88, B_CONTROL 0x3C00.

## Sample rates

| | | |
|---|---|---|
| Speaker | counts = SYSCLK / 4 / rate = 36 000 000 / rate, rounded. Timer 4: reload 0xC0020088 = 0x10000 − counts, then control 0xC0020080 = 0x2060 | *derived; the value for 16 kHz measured* |
| Microphone | v + 1 = SYSCLK / 64 / rate = 2 250 000 / rate, rounded. 0xD0000070 bits 9:0 = v, bit 10 = 1 switches the clock on | *derived; 16 kHz measured in recordings, exact to 1 %* |

| Rate | Speaker: counts | Reload | Real rate | Microphone: v | v with bit 10 | Real rate |
|---|---|---|---|---|---|---|
| 8000 | 4500 | 0xEE6C | 8000 | 280 | 0x518 | 8007 |
| 11025 | 3265 | 0xF33F | 11026 | 203 | 0x4CB | 11029 |
| 12000 | 3000 | 0xF448 | 12000 | 187 | 0x4BB | 11968 |
| 16000 | 2250 | **0xF736** | 16000 | 140 | **0x48C** | 15957 |
| 22050 | 1633 | 0xF99F | 22045 | 101 | 0x465 | 22059 |
| 24000 | 1500 | 0xFA24 | 24000 | 93 | 0x45D | 23936 |
| 32000 | 1125 | 0xFB9B | 32000 | 69 | 0x445 | 32143 |
| 44100 | 816 | 0xFCD0 | 44118 | 50 | 0x432 | 44118 |
| 48000 | 750 | 0xFD12 | 48000 | 46 | 0x42E | 47872 |

- **Timer 4 overflows twice per sample**, once for each channel. In stereo every overflow takes one value out of the FIFO, in mono every second one. *Derived from three places that fit together: the setting itself, the way the
  original calculates the playing time of mono and stereo sound, and a second clock that it derives from the number of overflows*
- Timer 4 needs no interrupt (bit 14 of its control stays 0).
- Limits: speaker from 550 Hz, microphone from 2200 Hz, because of the width of the registers. The highest possible rates are unknown; the microphone was never used above 16 kHz.
- **The same rate for both:** counts = 16 × (v + 1). For 16 kHz that is 2256 counts, reload 0xF730. Useful for everything that this camera has recorded itself: otherwise it is played 0.27 % too fast, 1.6 s in 10 minutes. *calculated*
- Change a rate only while the stream is stopped. What happens otherwise is unknown.

## Amplifier

**No switch for an amplifier was found.** Pin 0x24 (IOC4) was taken for one at first and may still be called so in other places, but it is not used for the speaker:

| | |
|---|---|
| Who uses pin 0x24 | the driver of the **image sensor**. It sets the pin to 1 when it starts, and directly afterwards 0xD0000050 bits 3:0 = 0xA with bit 4 of the always-on register 0x03 = 0. Later it changes the pin only to choose between two sensors: 1 = the normal one, 0 = another one, whose picture is turned by 180°. *derived* |
| What the original does for the speaker | nothing. The place where it could switch an amplifier is there, but empty; nothing happens before or after a sound except what is written below. *derived* |
| Running camera | pin 0x24 is 1 in all states, also in silence. *measured* |

So for the sound: **set pin 0x24 to 1 at the start and never touch it again**, together with the regulator at 0xA. That is the state in which the camera is known to play sound. Whether the sound needs it is unknown; with 0 the image sensor may not answer (*guess*).
If there is an amplifier with a switch, it is on all the time, or it hangs on one of the two unknown pins that are 0 all the time (0x20 and 0x39, see [display.md](display.md#pins)). *guess*

## Speaker: registers

Base 0xC00E0000. Two channels, A (left) and B (right). In operation all samples go through A.

| Offset | Name here | Bits | |
|---|---|---|---|
| +0x00 | A_CONTROL | 3:0 | LEVEL, 0 to 15: resting voltage of the output (*guess*). Goes up slowly when the unit is switched on, 15 while something is played, 0 when stopped |
| | | 4 | 1 = output off, 0 = output driven |
| | | 5 | 1 while off and while LEVEL goes up, 0 in operation |
| | | 6 | MUTE, 1 = silent |
| | | 11 | always 1, meaning unknown |
| | | 12 | analog part on, for both channels |
| | | 13 | channel on |
| | | 14 | interrupt 0x3F on, when the FIFO wants samples. 0 with DMA |
| | | 15 | flag of this interrupt, w1c |
| +0x04 | A_DATA | 15:0 | next sample, signed. Target of the DMA |
| +0x08 | A_FIFO | 3:0 | read: how many samples are in the FIFO; 0 also if it is full (*measured*) |
| | | 7:4 | threshold for the interrupt: 8 |
| | | 8 | set once when the unit is switched on: FIFO on or reset (*guess*) |
| | | 15 | read: 1 = FIFO is full |
| +0x20 | B_CONTROL | 11:10 | MODE: **3 = mono, 2 = stereo** (both through A_DATA). 0 = two separate channels, never used |
| | | 12, 13 | both 1 in operation |
| | | 14, 15 | like A, interrupt **0x3E** |
| +0x24 | B_DATA | 15:0 | only for MODE 0; DMA request 0x0B |
| +0x28 | B_FIFO | | like A_FIFO |
| +0x2C | VOLUME | 5:0 | 0 to 63, for both channels |
| | | 8 | read: 1 = the analog part is still starting |

- Bits that are not named were never written with 1. Change single bits (read, change, write).
- 0x3F belongs to A and 0x3E to B.

## Speaker: switching on

Once, as early as possible: the original does it before it starts screen, card and even the cache. *derived*

| Step | Register | Value | Result |
|---|---|---|---|
| 1 | 0xD0000064 | bit 8 = 1 | step 18 of the [start order](system.md#start-order) |
| 2 | A_CONTROL, B_CONTROL | 0x30 and 0 | |
| 3 | A_CONTROL, B_CONTROL | write bit 15 = 1, then bit 14 = 0 | old flags are away, no interrupt |
| 4 | A_CONTROL | bit 12 = 1 | 0x1030 |
| 5 | VOLUME | 0 | |
| 6 | A_CONTROL | bits 13 and 11 = 1 | 0x3830 |
| 7 | A_CONTROL | bit 4 = 0, then bit 5 = 1 | 0x3820 |
| 8 | B_CONTROL | bits 13 and 12 = 1 | 0x3000 |
| 9 | **wait** | until VOLUME bit 8 = 0 | duration unknown. Use a limit of your own (100 ms) and go on after it |
| 10 | VOLUME | 0x10 | |
| 11 | A_FIFO, B_FIFO | bit 8 = 1, then bits 7:4 = 8 | 0x180 |
| 12 | A_CONTROL | LEVEL = 1, 3, 5, 7, 9, 11, 13, 15 with a **pause after each** | 0x3821 ... 0x382F |
| 13 | A_CONTROL | bits 5:4 = 0, LEVEL stays 15 | **0x380F**: ready |

- **Step 12 is what keeps the speaker from popping** (*guess*, but there is no other reason for it). The pause is a counting loop in the original that runs without the cache. Its length can only be estimated: at least 2 ms, more likely 10 to 25 ms for each of the 8 steps (*guess*).
  Start with 20 ms (160 ms in all, other things can be done meanwhile), then try less.
- No other waits. *derived*
- The boot ROM has already set LEVEL to 13 in a unit that is off, and nothing else. Step 2 sets it back to 0. *derived*

## Speaker: format

| | |
|---|---|
| Sample | 16 bits, signed, 0 = silence. *derived, in use* |
| Mono | MODE 3: one value per sample, both channels play it |
| Stereo | MODE 2: left, right, left, right ... in one stream to A_DATA. Left first is a *guess* (like in WAV files, nothing is swapped on the way) |
| In the register | bits 15:0. The DMA writes halves of words, a program can write the sample extended to 32 bits |
| 8 bits, unsigned, other formats | not known to the hardware; convert them |

There is probably only one small speaker, and nobody knows on which channel. So mix stereo files to mono, (L + R) / 2, and use MODE 3.

## Speaker: playing a buffer

| Step | | |
|---|---|---|
| 1 | buffer in RAM, address even; empty the write buffer of the [cache](system.md#cache) (0xFF000010 = 1) | |
| 2 | B_CONTROL bits 11:10 = 3 (mono) or 2 (stereo) | 0x3C00 or 0x3800. **Not set after switching on** |
| 3 | timer 4: reload, then control = 0x2060 | [Sample rates](#sample-rates) |
| 4 | A_CONTROL: LEVEL = 15, then MUTE = 0 | 0x380F |
| 5 | [DMA](system.md#dma): source = buffer, target = 0xC00E0004, count = number of 16 bit values, request 0x0A, time limit 0, control **0x554D** | in stereo two values per sample |
| 6 | interrupt 0x38, bit n of 0xD03001FC | **the last values are in the FIFO, up to 16 of them are still to be played** |
| 7 | [stop](#speaker-stopping-and-switching-off) | |

*derived, in use; request, target and timer measured*

- No burst (bits 17:16 of the control stay 0). The time limit has to be 0, because the requests come slowly.
- **Start at an exact moment:** do step 3 last. The DMA fills the FIFO and waits, the sound begins with the timer. *derived, in use for videos*
- **Pause:** bits 14:13 of the control of timer 4 = 0, nothing else. The DMA waits, nothing is lost. Go on with 0x2060. *derived, in use for videos.* For a longer pause set MUTE, too (*guess*).
- Position in a running piece: count minus what channel register +0x0C shows, minus up to 16. The source register +0x04 does not count, it shows the start of the piece. *measured after the end of a sound*

## Several buffers without a gap

For both directions. A DMA channel has **one place for a next piece**. *derived; a microphone stream was running like this in the snapshots*

| | The next piece is written | In use for | May be late by |
|---|---|---|---|
| **ahead**, recommended | while the piece before it is still running | microphone, sound of videos | nearly a whole piece |
| late | after the end; writing the count starts it | all other sounds: 3 buffers of 4672 bytes in turn, 146 ms each at 16 kHz | the content of the FIFO: 16 values = 1 ms at 16 kHz mono, 0.36 ms at 44.1 kHz; half of it in stereo |

| Step | Ahead |
|---|---|
| 1 | start piece 1 like a single one |
| 2 | directly afterwards write source, target and count of piece 2 into the same channel, **count last**. Nothing else |
| 3 | piece 1 ends: the channel goes on with piece 2 by itself. Bit n of 0xD03001FC = 1, interrupt 0x38 |
| 4 | in the interrupt: write bit n to 0xD03001FC, **then** source, target and count of piece 3 |
| 5 | and so on. The control register is not written again, the channel is not reset |

- The order in step 4 (flag first, then the new piece) is the one in use. The other way round is not proven: a piece that starts at once would meet the old flag.
- In step 4 the piece that has ended is **not** the one written last but the one before it.
- Never write two pieces ahead.
- While a piece is waiting, +0x0C (and +0x08 for the microphone) show the running one. +0x18 reads 1, although 0 was written. *measured. That this 1 means "a piece is waiting" is a guess*
- Nothing written in time: the channel stops after its last piece, the control register keeps its value, and a count written later starts it again. *derived, this is the way "late" works*
- If the interrupt is blocked for longer than a whole piece, two ends show as one flag.

**The FIFO of the speaker runs empty** when no piece comes in time. Nothing reports it, and what the speaker does then (last value or 0) is unknown. So have a buffer of zeros ready and send it when there is no data, or mute.

| What the original does without a next piece | |
|---|---|
| own sounds | [stops at once](#speaker-stopping-and-switching-off), the next sound starts from the beginning |
| videos, data late | nothing: timer and speaker stay on with an empty FIFO, up to 1.5 s, until there is data again. So it seems to do no harm (*guess*) |
| videos, end of the file | stops |

*derived*

## Speaker: volume

VOLUME bits 5:0. Can be written at any time, also during a sound. *derived*

| Setting of the original | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| VOLUME | 0 | 6 | 12 | 18 | 25 | 31 | 37 | 44 | 50 | 56 | 63 |

- These are 63 × percent / 100 without rounding. 37 (60 %) is the value after the start, before the saved setting is known.
- **It multiplies:** twice the number is twice the amplitude (*measured with the microphone, 1 kHz: 8 → 2051, 16 → 4361, 32 → 9616, 45 → 13277*). So equal steps for the ear need equal ratios, for example 4, 6, 8, 10, 14, 19, 26, 35, 47, 63. 0 with zeros as samples is silent (*measured*).
- *Measured with these ten steps and a tone of 1 kHz: 354, 575, 783, 981, 1372, 1854, 2503, 3260, 4370, 5925 on the microphone, so 2.0 to 4.2 dB per step, 2.6 dB on average.*
- With 1 kHz, amplitude 8000 of 32767 and VOLUME 53 or 63 the microphone of the same camera is overdriven (GAIN 0x0F); up to 45 the harmonics stay at 5 to 8 % (*measured*).
- Write the new value in one go and keep the other bits 0; an interim value of 0 would be a short gap.

## Speaker: stopping and switching off

**At once**, in the order of the original (*derived, in use*):

| Step | | |
|---|---|---|
| 1 | timer 4 control: bits 14:13 = 0 | the output stands still. Reads 0x60 afterwards, *measured* |
| 2 | A_CONTROL: MUTE = 1 | |
| 3 | A_CONTROL: LEVEL = 0 | 0x3840 |
| 4 | DMA channel: control = 0x200, then write bit n to 0xD03001FC | with interrupt 0x38 blocked |

- Step 4 may also come directly after step 1, videos do it that way. *derived*
- **At the end of a sound:** wait for the interrupt of the last piece and then for another 16 values (1 ms at 16 kHz), or put 16 zeros at the end of every sound. Then the same steps. The original does not wait and loses up to 1 ms.
- After "at once" up to 16 old values stay in the FIFO and are heard at the next start, because no step empties it (*derived*). Better (*guess*): DMA off, MUTE = 1, let the timer run for 16 more values, then stop it.
- **Against clicks** (*guess, to be tried*): let every sound begin and end with 0 and fade out over 5 ms before stopping in the middle. If the change of LEVEL between two sounds can be heard, leave it at 15 and use only MUTE (0x384F).
  The safest way is not to stop at all: play zeros in a circle of two buffers. It costs one interrupt per piece.

**Off**, before the camera is switched off: the original only sets VOLUME to 0. It contains a complete order, too, but never uses it (*derived, never tried*):

| Step | |
|---|---|
| 1 | A_CONTROL bit 12 = 0 |
| 2 | **wait 305 ms** |
| 3 | 0xC0000130 = 0 (unknown; reads 0 all the time, *measured*, so it can be left out) |
| 4 | bit 13 = 0 in A_CONTROL and B_CONTROL |
| 5 | A_CONTROL bits 5:4 = 3, then LEVEL = 0 |

Before step 1 it is reasonable to let LEVEL go down from 15 to 0 in the same steps as on the way up. *guess*

## Speaker: without DMA

Useful for first tests. *derived; the original contains this way but never uses it*

| Way | |
|---|---|
| looking | as long as A_FIFO bit 15 = 0, write a sample to A_DATA |
| interrupt 0x3F | A_CONTROL bit 14 = 1. In the interrupt: write bit 15 = 1, then up to 16 − threshold = 8 samples, each only if A_FIFO bit 15 = 0. After the last sample of the sound bit 14 = 0 |

Everything else (MODE, timer 4, LEVEL, MUTE) as with DMA.

## Microphone: registers

**Analog part**, in the block of the [converter](power.md#converter). Base 0xC00D0000; the whole block repeats every 0x80 bytes (*measured*).

| Offset | Bits | | |
|---|---|---|---|
| +0x40 | 4:0 | INPUT: 0 = off, **0x17 = microphone**. 0x1B = another input (line?), 0x15 = a third variant, both never used | *derived* |
| | 5 | reads 1, an option that was never written | *measured* |
| | 15:11, 10:6 | two gains for input 0x1B, 0x10 each. 0 for the microphone | *derived* |
| +0x44 | 4:0 | **GAIN** of the microphone. The original uses 0x0F | *measured* |
| | 7:5 | 0 | |
| | 8 | 1 = on | *derived* |
| | 9 | reads 1, never written | *measured* |
| | 11 | option, never used | *derived* |
| +0x58 | 14:0 | unknown value, 0, never used | *derived* |
| +0x70 to +0x7C | | [automatic gain](#microphone-gain), off | |

**Receiver**, base 0xC0200000. Only bits 4:0 of the address count, the unit repeats every 0x20 bytes.

| Offset | Name here | Bits | | |
|---|---|---|---|---|
| +0x10 | CONTROL | 0 | on. Stays 1 after a recording | *measured* |
| | | 5, 14 | 1 | *measured* |
| | | 12:11 | 1, some mode | *measured* |
| | | 9 | 1 after a reset, has to become 0 | *measured* |
| | | 18 | 1 = empties the FIFO. Write 1, then 0 | *derived* |
| | | 19 | 1, meaning unknown | *measured* |
| | | 21 | 1 = packs two samples of **one** channel into each word, 0 = one word per sample with both channels, see [Left or right](#microphone-left-or-right) | *measured* |
| +0x14 | DATA | 15:0, 31:16 | with bit 21 = 0: one sample in one of the halves, the other half is 0. With bit 21 = 1: the earlier and the later sample | *measured* |
| +0x18 | STATUS | | 1 before the first use, 0x101 afterwards. Never used, meaning unknown | *measured* |

CONTROL as a whole: **0x084821** in operation (the original: 0x284821), 0x4A20 after a reset. *measured*

**Clock:** 0xD0000070, bits 9:0 = v, bit 10 = on. See [Sample rates](#sample-rates).

## Microphone: switching on

**Once at the start** of the program, directly after the speaker. *derived, values measured*

| Step | Register | Value | Reads |
|---|---|---|---|
| 1 | 0xD0000064 | bit 8 = 1 (on already) | 0x14D |
| 2 | 0xC00D0040 | INPUT = 0, then 0x17 | 0x37 |
| 3 | 0xC00D0044 | set the bits 0x10F: on, GAIN 0x0F | 0x30F |

There are no waits. It stays on, and then a recording is good from its first sample: the offset does not drift (*measured, 10 ms steps*). How long the analog part needs directly after step 3 is unknown.

**Before every recording:**

| Step | | |
|---|---|---|
| 1 | start the DMA into the first buffer and write the second one [ahead](#several-buffers-without-a-gap) | see [Recording](#microphone-recording) |
| 2 | CONTROL = 0x4820, then bit 19 = 1 (the original also bit 21, [better not](#microphone-left-or-right)) | 0x084820 |
| 3 | 0xD0000070 bits 9:0 = v, bit 10 = 0 | |
| 4 | CONTROL bit 18 = 1, then 0 | FIFO is empty |
| 5 | CONTROL bit 0 = 1 | 0x084821 |
| 6 | 0xD0000070 bit 10 = 1 | samples are coming |
| 7 | wait until CONTROL bit 0 reads 1, with a limit of your own | the original looks every 10 ms and has no limit |

*derived, in use for every recording with the same rate as the one before*

**A trap with a new rate.** Then the original switches the clock on in step 3 already, waits for up to 10 ms and sets bit 21 only after that. The words of this time go through the DMA into the buffer, although bit 0 is still 0,
and they contain only one sample (bits 31:16) and 0 in bits 15:0: 80 words in one recording, 11 in another (*measured*; the reason is a *guess*, but the numbers fit the wait).
With the order above it should not happen. To be on the safe side throw the first 20 ms away.

## Microphone: left or right

The receiver is made for two channels, the microphone is on one of them and the other one is always exactly 0. **On which one it is, is decided by chance** whenever the amplifier is switched on (GAIN bit 8, sometimes also when INPUT changes) and stays like that until the next time. *Measured: about half of 200 starts each way. The order of the steps, waiting times, the clock, stopping and starting the receiver make no difference.*

| CONTROL bit 21 | Microphone on the first channel | on the second one |
|---|---|---|
| 1, packed | two samples in every word, the earlier one in bits 15:0 | **only zeros, the recording is silent** |
| 0 | one sample per word in bits 31:16, bits 15:0 = 0 | one sample per word in bits 15:0, bits 31:16 = 0 |

So keep bit 21 = 0 and add the two halves of every word: that is always the sample. The DMA then moves one word per sample. *Measured: 14 starts, 7 of each kind, all of them right*

## Microphone: recording

| | | |
|---|---|---|
| DMA | source 0xC0200014, target = buffer, count = number of **words** = samples (with bit 21 = 1 half of it), request 0x0F, time limit 0, control **0x698D** | *derived, in use* |
| Buffer | start and length multiples of 16 bytes because of the [cache](system.md#cache); forget the range before the piece starts and before reading it | *derived* |
| Endless | [one piece ahead](#several-buffers-without-a-gap); in the recordings there is no jump between two pieces | *measured* |
| No free buffer | the original lets the piece go to 0xF8500000, where writes disappear. The stream goes on, only this piece is missing | *derived* |
| Too late | the FIFO runs over, samples are lost. Nothing is known that reports it | *guess* |

**Do not use units of 16 bits.** There is one request per word, and such a DMA takes only bits 15:0 of it: every second sample is lost, the real rate is half. *Measured: 4000 instead of 8000 samples per second; that it is the lower half is derived*

| | Rate | DMA | Buffers | |
|---|---|---|---|---|
| Original, videos | 16 kHz (v = 140) | 32 bits | 6, each 32000 bytes = 16000 samples = 1 s | *derived; the files contain exactly these pieces, measured* |
| Test, only the loudness | setting 8 kHz (v = 280), really 4004 samples per second | 16 bits | 2, each 2048 bytes = 1024 samples = 0.26 s. Once per picture it looks at the DMA registers to see how far it has got | *measured* |

- The sound in the video files is PCM, 16 bits, mono, 16000 Hz, exactly as it comes from the unit: the offset is still in it. *measured*
- For a new driver: 16 kHz, units of 32 bits, pieces of 256 to 1024 words (32 to 128 ms). For 8 kHz use v = 280 and the same kind of DMA.

## Microphone: format, offset, noise

16 bits, signed. Packed (bit 21 = 1) there are two samples per word, the earlier one in bits 15:0, so in RAM they simply follow each other. *Measured: neighbours inside of a word and across two words differ by the same amount*

From two recordings in a normal room, GAIN 0x0F, 5 s each (*measured*):

| | Recording 1 | Recording 2 |
|---|---|---|
| Offset (mean value) | +251 | +259 |
| Loudness of everything around it (rms) | 179 | 150 |
| Quietest 50 ms (rms), upper limit for the own noise | 88 | 92 |
| Lowest and highest sample | −340, 1347 | −308, 861 |

- Subtract the offset with a slow average (some 100 ms), not with a fixed number: it may be different on every camera and with every GAIN (*guess*).
- Speech in a room uses only a small part of the range. There is room for more GAIN.

## Microphone: gain

GAIN = bits 4:0 of 0xC00D0044, 0 to 0x1F, 0x0F in use. A larger value is louder (*guess*: the original treats 0x1F as the highest one). **The dB per step are unknown**, 1.5 dB would be usual for 5 bits (*guess*).

**Automatic gain:** the hardware seems to have one. The original contains the settings but never uses them; all four registers read 0 (*measured*). Bits *derived*, meanings *guess*:

| Offset | Bits | |
|---|---|---|
| +0x70 | 15 | on |
| | 14:8 | a value of 7 bits, target level? |
| | 7:6, 5:4 | two values of 2 bits, speeds? |
| | 3 | option |
| | 2:0 | are set to 7 together with bit 15 |
| +0x74 | 15:8, 7:0 | two values of 8 bits, times or limits? |
| +0x78 | 0 | on, noise gate? |
| | 11:5 | a value of 7 bits, its limit? |
| +0x7C | 7:0 | read only, the gain at the moment? |

Until somebody has tried it, do it in the program: measure the loudness of a piece and change GAIN by one step.

## Microphone: stopping and switching off

| Step | | |
|---|---|---|
| 1 | 0xD0000070 bit 10 = 0 | no more samples |
| 2 | wait 10 ms | the original waits until the next tick, 0 to 10 ms |
| 3 | CONTROL bit 18 = 1, then 0 | FIFO is empty |
| 4 | DMA channel: +0x0C shows how many words are missing in the last piece. Then control = 0x200, write bit n to 0xD03001FC | without the clock the DMA would never end by itself |

*derived, in use. Leave the analog part on.*

Completely off: INPUT = 0. Leave 0xD0000064 bits 10:8 alone, because the converter for keys and battery probably needs them, too (*guess*). *Derived, never used by the original*

## Both at the same time

**Yes.** The microphone can run all the time in photo mode while key sounds are played. *in use; nobody has looked at the samples of such a moment*

| | Speaker | Microphone | Shared |
|---|---|---|---|
| Registers | 0xC00E0000 | 0xC00D0040, 0xC0200000 | no |
| Clock | timer 4 | 0xD0000070 | only SYSCLK. Any two rates are possible |
| DMA | request 0x0A, own channel | request 0x0F, own channel | the four channels, the registers 0xD03001F4 and 0xD03001F8, interrupt 0x38 |
| Supply | 0xD0000064 bits 10:8 | the same | **yes**, probably also with the converter for keys and battery (*guess*) |

- The microphone hears the speaker. The hardware has nothing against it, so ignore the loudness while a sound is played.
- To play what is being recorded (echo and the like) use [the same rate for both](#sample-rates), otherwise one side slowly runs away from the other.

## Never touched, start values

| Register | | |
|---|---|---|
| 0xC00E000C to 0xC00E001C, 0xC00E0030 and up | never touched, never read. Existence unknown | *derived* |
| 0xC00E0000 | bits 3:0 = 0xD from the boot ROM, the rest as after a reset, unknown | *derived* |
| 0xC00D0048 | reads 4, never touched | *measured* |
| 0xC00D004C to 0xC00D0054, 0xC00D005C to 0xC00D006C | read 0, never touched | *measured* |
| 0xC0200000 to 0xC020000C | never touched. Reading gives the last value on the bus, so probably nothing is there. 0xC0200004 is named as target of request 0x0E, a way out that nobody uses | *measured / derived* |
| 0xC020001C | reads the same as STATUS | *measured* |
| 0xC0210000, 0xC0220000, 0xC0230000 | three more receivers are named in the list of DMA requests, never used | *derived* |
| 0xC0200010, 0xC0200018, 0xD0000070 | 0x4A20, 1, 0x1E before the first recording | *measured* |

## Check list

Values of the running camera, *measured*. "usb" is a start with the cable, before the microphone was used for the first time; in "photo" and "video" the microphone was running all the time.

| Register | usb | home | photo | video |
|---|---|---|---|---|
| 0xC00D0040 | 0x37 | 0x37 | 0x37 | 0x37 |
| 0xC00D0044 | 0x30F | 0x30F | 0x30F | 0x30F |
| 0xC0200010 | 0x4A20 | 0x284821 | 0x284821 | 0x284821 |
| 0xC0200018 | 1 | 0x101 | 0x101 | 0x101 |
| 0xD0000070 | 0x1E | 0x118 | 0x518 | 0x518 |
| 0xC0020080 (timer 4, stopped) | 0x60 | 0x60 | 0x60 | 0x60 |
| 0xC0020088 | 0xF736 | 0xF736 | 0xF736 | 0xF736 |
| 0xD0000064 | 0x14D | 0x14D | 0x14D | 0x14D |
| 0xD0000050 | 0x1A | 0x1A | 0x1A | 0x1A |
| 0xD0100030 bits 2 and 1 (interrupts 0x3E, 0x3F) | 0 | 0 | 0 | 0 |
| Pin 0x24, output value | 1 | 1 | 1 | 1 |
| 0xD03001F4 (request numbers) | 0x76543288 | 0x765432A8 | 0x765432AF | 0x765432AF |
| 0xD0300048 (channel 1, target: speaker after a key sound) | | 0xC00E0004 | 0xC00E0004 | 0xC00E0004 |
| 0xD0300000 (channel 0, microphone in units of 16 bits; bit 15 toggles) | | | 0xD98F | 0x598F |

Expected at 0xC00E0000, *derived, not yet compared*. Bits that the hardware sets itself may be added:

| State | A_CONTROL | B_CONTROL |
|---|---|---|
| after switching on | 0x380F | 0x3000 |
| playing, mono / stereo | 0x380F | 0x3C00 / 0x3800 |
| after a sound | 0x3840 | as before |

## For a model on the PC

**Speaker**

| The program does | The hardware | Sure |
|---|---|---|
| A_CONTROL bit 12: 0 → 1 | VOLUME bit 8 = 1 for some ms (take 5), then 0 | *derived; duration a guess* |
| timer 4 runs | an overflow every 2 × (0x10000 − reload) cycles of SYSCLK | *measured for other timers* |
| overflow | stereo: takes one value out of the FIFO, left and right in turn. Mono: only every second overflow, for both sides | *derived* |
| writes A_DATA | one value into the FIFO of 16. A_FIFO bit 15 = 1 as long as 16 are inside | *derived* |
| DMA with request 0x0A | the request is there as long as a value fits into the FIFO and A_CONTROL bit 13 = 1. So the first 16 values go at once, then one for each value played. The flag comes when the last one is in the FIFO, 16 values before the end of the sound | *guess, but the rest follows from it* |
| timer 4 stopped | the FIFO is filled (at most 16 values), then the DMA waits. It goes on when the timer runs again | *derived* |
| A_CONTROL bit 14 = 1 | at most "threshold" values in the FIFO: bit 15 = 1, interrupt 0x3F until bit 15 is cleared | *guess* |
| MUTE = 1 | silence, the FIFO is emptied by the timer all the same | *guess* |

**Microphone**

| The program does | The hardware | Sure |
|---|---|---|
| 0xD0000070 bit 10 = 1 | a new sample every 64 × (v + 1) cycles of SYSCLK, also while CONTROL bit 0 = 0 | *measured / guess* |
| GAIN bit 8: 0 → 1 | chooses the channel by chance | *measured* |
| CONTROL bit 21 = 1 | word = earlier sample + later sample × 0x10000, or 0 | *measured* |
| CONTROL bit 21 = 0 | word = one sample × 0x10000, or one sample in bits 15:0 | *measured* |
| DMA with request 0x0F | the request is there as soon as a word is in the FIFO. Units of 32 bits take the word, units of 16 bits take bits 15:0 and the rest is lost | *measured; bits 15:0 derived* |
| nobody fetches the words | the FIFO (take 8 words) runs over, the oldest or the newest are lost | *guess* |
| CONTROL bit 18 = 1 | FIFO empty | *derived* |
| 0xD0000070 bit 10 = 0 | no more words. A running DMA waits for ever | *derived* |
| CONTROL bit 0 = 1 | reads 1 at once | *guess* |

Good test signal: a sine + 250 + noise with rms 90.

**DMA channel, for both**

| The program does | The hardware | Sure |
|---|---|---|
| writes a count while the channel is running | keeps source, target and count as the next piece. When the running piece ends: flag bit n = 1 **and** the next piece starts in the same moment | *derived* |
| writes a count, the channel is on (control bit 0 = 1) and has nothing left | starts at once | *derived* |
| writes nothing | the channel stops, flag bit n = 1, control keeps bit 0 | *derived* |

**Worth a complaint of the model:** LEVEL jumps by more than 2 while MUTE = 0 (would pop); samples with MODE = 0; the FIFO runs empty in the middle of a sound; a second piece written ahead before the first has been taken over; a DMA with burst or with a
time limit; units of 16 bits from the microphone; a microphone buffer that is not aligned to 16 bytes; a new rate during a stream; 0xD0000064 bits 10:8 or pin 0x24 changed; VOLUME bit 8 not waited for.

The model can write the values that leave the FIFO with their time into a WAV file. Then length, pitch and gaps can be checked with a sine.

## Still to be measured

The first four decide whether the page is right; they need only some minutes. The microphone can measure the speaker, so nobody has to listen.

| What | How |
|---|---|
| **All registers 0xC00E0000 to 0xC00E002C** | read them in the running original: idle, during a long sound, after it. Compare with the [check list](#check-list) |
| **Does the sound need pin 0x24?** | play a tone, set the pin to 0 for one second. Also ask the image sensor for its number over I²C in both states |
| **How long must a step of the ramp be?** | switch on with pauses of 2, 5, 10, 20, 40 ms and record with the microphone: highest sample during the ramp |
| Duration of VOLUME bit 8 | count the milliseconds in step 9 |
| dB of GAIN, noise and offset | the same tone, GAIN 0 to 0x1F; then the same in silence |
| Which channel is the speaker on? Left first? | stereo, tone only in the first value of each pair, then only in the second |
| Meaning of A_FIFO bit 8 | write it once more while samples are in the FIFO, look at bits 3:0 |
| What does the speaker do with an empty FIFO? | tone, then no next piece, no mute: record it |
| Is the change of LEVEL between two sounds audible? | record a start and a stop with zeros as data, once with LEVEL 0 and once with 15 in between |
| End of a DMA stream | two short pieces and no third: read control, +0x0C, +0x18 and 0xD03001FC. Then write a count: does it start? Is the flag right if it is cleared only afterwards? |
| Order of the microphone start | clock last, new rate: are the first words complete? |
| Meaning of CONTROL bit 19, STATUS | change one bit at a time and look at 16 words. Let the FIFO run over and read STATUS |
| Exact rate and highest rate of the microphone | count the words of 10 s at 16, 32 and 48 kHz |
| Automatic gain | +0x70 = 0x8007 and a loud, then a quiet tone: does +0x7C move? |
| Both at the same time | record while a tone is played at another rate: are there gaps or jumps? |
