/* VeedPack SDK: the first function of every program on the card */
#include "veedpack.h"

const struct veedpack *veedpack;

__attribute__((used, section(".start"))) void start(const struct veedpack *v)
{
    veedpack = v;
    program();
}
