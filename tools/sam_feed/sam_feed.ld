/* one relocatable piece: .bss or .data here would be a mistake, so the link fails on them */
SECTIONS
{
    . = 0;
    .text : { *(.text.0) *(.text*) *(.rodata*) . = ALIGN(4); _end = .; }
    .bad : { *(.data*) *(.bss*) *(.got*) *(COMMON) }
    ASSERT(SIZEOF(.bad) == 0, "sam_feed.c must have no variables")
    /DISCARD/ : { *(.ARM*) *(.comment) *(.note*) *(.interp) *(.dyn*) *(.gnu*) *(.hash) *(.rel*) }
}
