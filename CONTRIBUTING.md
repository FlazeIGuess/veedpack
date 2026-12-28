# Contributing

Thank you for your help. One rule matters more than all others:

## Two roles

| Role | May look at the manufacturer's program | Writes |
|---|---|---|
| Describing | yes, in a copy from their own camera | pages in `docs/hardware/`, the model in `tests/machine.py` |
| Writing | **never** | the code that has to know the hardware: `src/kernel/`, `src/drivers/`, `src/files/`, and films, music and USB in `src/services/` |

**If you have ever looked at the machine code of the original firmware, please do not write code for these folders.** Describe what you have found instead; that is at least as useful.

The pages, effects and tools in `src/ui/` are a design of our own. Please invent new ones, and do not copy those of the original.

Never put any of this into an issue, a page or a commit:

- the original firmware or parts of it, also not as a listing or as translated code
- its pictures, sounds, texts and tables
- a copy of your chip (it contains your photos, too)

Facts about the hardware are welcome: which register does what, which order, which times. Use your own words, and say how you know it: measured, derived or guessed.

## Code

- C11, short functions, plain names, English. Comments say why.
- No warnings. `python make.py test` has to pass, and new code comes with a test.
- Nothing may hang: every wait has a time limit.
- Say what you have tried on a real camera and what only in the model.
