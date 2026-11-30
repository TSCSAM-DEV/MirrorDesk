// Custom C runtime entry for the static Linux build.
//
// Identical to glibc's Scrt1.o _start, but resolving __libc_start_main with
// the GLIBC_2.2.5 symbol version instead of GLIBC_2.34, so the binary runs
// on older distributions (Ubuntu 20.04). The stock CRT object is replaced on
// the link command line (release/build_linux.sh passes -nostartfiles with
// this object first).
    .text
    .globl _start
    .type _start, @function
_start:
    endbr64
    xor  %ebp, %ebp
    mov  %rdx, %r9
    pop  %rsi
    mov  %rsp, %rdx
    and  $-16, %rsp
    push %rax
    push %rsp
    xor  %r8d, %r8d
    xor  %ecx, %ecx
    lea  main(%rip), %rdi
    lea  sc_start_main(%rip), %rax
    call *%rax
    hlt
    .size _start, .-_start

    .text
    .globl sc_start_main
    .type sc_start_main, @function
sc_start_main:
    .cfi_startproc
    sub  $8, %rsp
    call sc_start_main_inner@PLT
    add  $8, %rsp
    ret
    .cfi_endproc
    .size sc_start_main, .-sc_start_main

    .symver sc_start_main_inner, __libc_start_main@GLIBC_2.2.5

// -nostartfiles also drops crtbegin.o, which normally defines __dso_handle
// (referenced by libc_nonshared.a's atexit wrapper). Define it here; NULL
// marks a non-shared (executable) module, which is what the atexit path
// expects.
    .section .data.rel.local, "aw", @progbits
    .align 8
    .globl __dso_handle
__dso_handle:
    .quad 0

    .section .note.GNU-stack,"",@progbits
