/* Test of services/avi.c. tests/test_avi.py calls the functions one by one; files, memory and clock are played by Python: each of their functions is only a trap.
 * What goes in and out lies in "box", because reading registers from outside is slow */
#include "../src/services/avi.h"

u32 box[5];                                                 /* trap: number, three arguments, result. Call: three arguments, function; the result takes the first place */

#define TRAP(number, name) __asm__(".text\n .arm\n .align 2\n .global " #name "\n" #name ": ldr r12, =box\n stmib r12, {r0-r2}\n mov r0, #" #number "\n str r0, [r12]\n" \
                                   " svc #0\n ldr r12, =box\n ldr r0, [r12, #16]\n bx lr\n .ltorg\n");
TRAP(0, file_open)
TRAP(1, file_read)
TRAP(2, file_write)
TRAP(3, file_seek)
TRAP(4, file_tell)
TRAP(5, file_size)
TRAP(6, file_reserve)
TRAP(7, file_sync)
TRAP(8, file_close)
TRAP(9, file_remove)
TRAP(10, mem_alloc)
TRAP(11, mem_free)
TRAP(12, now_ms)

void call(void), done(void);
__asm__(".text\n .arm\n .align 2\n .global call, done\ncall: ldr r4, =box\n ldmia r4, {r0-r3}\n mov lr, pc\n bx r3\n str r0, [r4]\ndone: b done\n .ltorg\n");

__attribute__((used, section(".table"))) const void *const table[] = {
    box, call, done,
    avi_create, avi_add_picture, avi_add_sound, avi_sync, avi_size, avi_finish, avi_repair, avi_open, avi_next, avi_take, avi_jump, avi_time, avi_close,
};
