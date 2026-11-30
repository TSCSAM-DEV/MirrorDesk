// GLIBC compatibility shim for the Linux static build
//
// The bundled SDL3 and FFmpeg archives reference libc symbols by their
// newest version tags (__isoc23_*, strlcpy, the pthread/dlopen/stat entry
// points re-tagged GLIBC_2.34 when libpthread merged into libc, and so on).
// A binary linked on a recent distribution therefore refuses to start on an
// older one (Ubuntu 20.04 ships glibc 2.31).
//
// Every symbol below is defined locally so the binary binds here, and each
// body forwards to the OLDEST available libc version through a dedicated
// .symver reference.
//
// HIDDEN is essential: a wrapper exported from the dynamic symbol table
// would be found first by the dynamic loader for the versioned reference
// inside its own body, so the call would land back in the wrapper and loop
// forever. With hidden visibility only the versioned libc reference is
// exported, while the static archives' unversioned references still bind
// to the local wrapper at link time.
//
// out/check_shim.py verifies this on the linked binary (release/build_linux.sh
// runs it).
//
// The build disables LTO (-Db_lto=false in release/build_linux.sh): link-time
// optimisation may fold the forwarding call back onto the wrapper.

// Symbols here deliberately redefine libc entry points, so the headers
// do not prototype them.
#pragma GCC diagnostic ignored "-Wmissing-prototypes"

#include <dlfcn.h>
#include <errno.h>
#include <glob.h>
#include <math.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <unistd.h>
#include <wchar.h>

// Declares `old_<name>` as a reference to `<name>@<version>` in libc. It is
// only ever declared, never defined, in this file.
#define FORWARD(old, name, version) \
    __asm__(".symver " #old "," #name "@" #version)

// ---------------------------------------------------------------------------
// Implemented locally (no suitable old libc symbol to forward to).
// ---------------------------------------------------------------------------

__attribute__((visibility("hidden"))) size_t strlcpy(char *dst, const char *src, size_t size) {
    size_t len = strlen(src);
    if (size) {
        size_t n = len < size - 1 ? len : size - 1;
        memcpy(dst, src, n);
        dst[n] = '\0';
    }
    return len;
}

__attribute__((visibility("hidden"))) size_t strlcat(char *dst, const char *src, size_t size) {
    size_t dlen = strnlen(dst, size);
    if (dlen == size) {
        return dlen + strlen(src);
    }
    return dlen + strlcpy(dst + dlen, src, size - dlen);
}

__attribute__((visibility("hidden"))) size_t wcslcpy(wchar_t *dst, const wchar_t *src, size_t size) {
    size_t len = wcslen(src);
    if (size) {
        size_t n = len < size - 1 ? len : size - 1;
        wmemcpy(dst, src, n);
        dst[n] = L'\0';
    }
    return len;
}

__attribute__((visibility("hidden"))) size_t wcslcat(wchar_t *dst, const wchar_t *src, size_t size) {
    size_t dlen = wcsnlen(dst, size);
    if (dlen == size) {
        return dlen + wcslen(src);
    }
    return dlen + wcslcpy(dst + dlen, src, size - dlen);
}

__attribute__((visibility("hidden"))) int memfd_create(const char *name, unsigned int flags) {
    return (int) syscall(__NR_memfd_create, name, flags);
}

__attribute__((visibility("hidden"))) void *reallocarray(void *ptr, size_t nmemb, size_t size) {
    size_t total = 0;
    if (nmemb && size && __builtin_mul_overflow(nmemb, size, &total)) {
        errno = ENOMEM;
        return NULL;
    }
    return realloc(ptr, total);
}

// ---------------------------------------------------------------------------
// Math: the float/double variants were re-tagged in GLIBC 2.27/2.29; the
// GLIBC_2.2.5 entries have identical behaviour.
// ---------------------------------------------------------------------------

#define MATH1(name, type) \
    FORWARD(old_##name, name, GLIBC_2.2.5); \
    extern type old_##name(type); \
    __attribute__((visibility("hidden"))) \
    type name(type x) { return old_##name(x); }

#define MATH2(name, type) \
    FORWARD(old_##name, name, GLIBC_2.2.5); \
    extern type old_##name(type, type); \
    __attribute__((visibility("hidden"))) \
    type name(type x, type y) { return old_##name(x, y); }

MATH1(exp, double)
MATH1(exp2, double)
MATH1(log, double)
MATH2(pow, double)
MATH1(expf, float)
MATH1(exp2f, float)
MATH1(logf, float)
MATH1(log2f, float)
MATH2(powf, float)

// fmod/fmodf were re-tagged in GLIBC 2.38 and hypot in 2.35. Do NOT use the
// __builtin_* forms here: on x86-64 GCC lowers them to a call to the libc
// name, which is this very function.
MATH2(fmod, double)
MATH2(fmodf, float)
MATH2(hypot, double)

// ---------------------------------------------------------------------------
// scanf/strtol: the __isoc23_ variants only add binary ("0b") literals in
// base 0/2, which neither scrcpy nor the bundled libraries rely on.
// ---------------------------------------------------------------------------

#define ISOC23(isoc, name, ret, params, args) \
    FORWARD(old_##isoc, name, GLIBC_2.2.5); \
    extern ret old_##isoc params; \
    __attribute__((visibility("hidden"))) \
    ret isoc params { return old_##isoc args; }

ISOC23(__isoc23_strtol, strtol, long,
       (const char *nptr, char **endptr, int base), (nptr, endptr, base))
ISOC23(__isoc23_strtoll, strtoll, long long,
       (const char *nptr, char **endptr, int base), (nptr, endptr, base))
ISOC23(__isoc23_strtoul, strtoul, unsigned long,
       (const char *nptr, char **endptr, int base), (nptr, endptr, base))
ISOC23(__isoc23_strtoull, strtoull, unsigned long long,
       (const char *nptr, char **endptr, int base), (nptr, endptr, base))
ISOC23(__isoc23_wcstol, wcstol, long,
       (const wchar_t *nptr, wchar_t **endptr, int base), (nptr, endptr, base))
ISOC23(__isoc23_vsscanf, vsscanf, int,
       (const char *str, const char *format, va_list ap), (str, format, ap))
ISOC23(__isoc23_vfscanf, vfscanf, int,
       (FILE *stream, const char *format, va_list ap), (stream, format, ap))

__attribute__((visibility("hidden"))) int __isoc23_sscanf(const char *str, const char *format, ...) {
    va_list ap;
    va_start(ap, format);
    int ret = __isoc23_vsscanf(str, format, ap);
    va_end(ap);
    return ret;
}

__attribute__((visibility("hidden"))) int __isoc23_fscanf(FILE *stream, const char *format, ...) {
    va_list ap;
    va_start(ap, format);
    int ret = __isoc23_vfscanf(stream, format, ap);
    va_end(ap);
    return ret;
}

// ---------------------------------------------------------------------------
// pthread / dl / sem / misc: re-tagged in GLIBC 2.32-2.34 (2.27-2.29 for a
// few). Forwarded to the oldest available version.
// ---------------------------------------------------------------------------

#define SHIM0(ret, name, version) \
    FORWARD(old_##name, name, version); \
    extern ret old_##name(void); \
    __attribute__((visibility("hidden"))) \
    ret name(void) { return old_##name(); }

#define SHIM1(ret, name, version, t1, a1) \
    FORWARD(old_##name, name, version); \
    extern ret old_##name(t1); \
    __attribute__((visibility("hidden"))) \
    ret name(t1 a1) { return old_##name(a1); }

#define SHIM2(ret, name, version, t1, a1, t2, a2) \
    FORWARD(old_##name, name, version); \
    extern ret old_##name(t1, t2); \
    __attribute__((visibility("hidden"))) \
    ret name(t1 a1, t2 a2) { return old_##name(a1, a2); }

#define SHIM3(ret, name, version, t1, a1, t2, a2, t3, a3) \
    FORWARD(old_##name, name, version); \
    extern ret old_##name(t1, t2, t3); \
    __attribute__((visibility("hidden"))) \
    ret name(t1 a1, t2 a2, t3 a3) { return old_##name(a1, a2, a3); }

// --- dlfcn -----------------------------------------------------------------
SHIM2(void *, dlopen, GLIBC_2.2.5, const char *, filename, int, flags)
SHIM2(void *, dlsym, GLIBC_2.2.5, void *, handle, const char *, symbol)
SHIM1(int, dlclose, GLIBC_2.2.5, void *, handle)
SHIM0(char *, dlerror, GLIBC_2.2.5)

// --- pthread ---------------------------------------------------------------
FORWARD(old_pthread_create, pthread_create, GLIBC_2.2.5);
extern int old_pthread_create(pthread_t *, const pthread_attr_t *,
                              void *(*)(void *), void *);
__attribute__((visibility("hidden"))) int pthread_create(pthread_t *thread, const pthread_attr_t *attr,
                   void *(*start)(void *), void *arg) {
    return old_pthread_create(thread, attr, start, arg);
}

SHIM2(int, pthread_join, GLIBC_2.2.5, pthread_t, thread, void **, retval)
SHIM1(int, pthread_detach, GLIBC_2.2.5, pthread_t, thread)
FORWARD(old_pthread_once, pthread_once, GLIBC_2.2.5);
extern int old_pthread_once(pthread_once_t *, void (*)(void));
__attribute__((visibility("hidden"))) int pthread_once(pthread_once_t *once_control, void (*init_routine)(void)) {
    return old_pthread_once(once_control, init_routine);
}

SHIM2(int, pthread_attr_setstacksize, GLIBC_2.2.5, pthread_attr_t *, attr,
      size_t, stacksize)
SHIM2(int, pthread_condattr_setclock, GLIBC_2.3.3, pthread_condattr_t *, attr,
      clockid_t, clock_id)
SHIM1(int, pthread_mutexattr_init, GLIBC_2.2.5, pthread_mutexattr_t *, attr)
SHIM2(int, pthread_mutexattr_settype, GLIBC_2.2.5, pthread_mutexattr_t *, attr,
      int, type)
SHIM1(int, pthread_mutexattr_destroy, GLIBC_2.2.5, pthread_mutexattr_t *, attr)
SHIM1(int, pthread_mutex_trylock, GLIBC_2.2.5, pthread_mutex_t *, mutex)
FORWARD(old_pthread_key_create, pthread_key_create, GLIBC_2.2.5);
extern int old_pthread_key_create(pthread_key_t *, void (*)(void *));
__attribute__((visibility("hidden"))) int pthread_key_create(pthread_key_t *key, void (*destructor)(void *)) {
    return old_pthread_key_create(key, destructor);
}
SHIM1(int, pthread_key_delete, GLIBC_2.2.5, pthread_key_t, key)
SHIM1(void *, pthread_getspecific, GLIBC_2.2.5, pthread_key_t, key)
// Written out by hand: glibc declares pthread_setspecific with
// access(none, 2), and the mismatch with the plain extern made GCC report a
// bogus "value may be used uninitialized" on the generic SHIM2.
FORWARD(old_pthread_setspecific, pthread_setspecific, GLIBC_2.2.5);
extern int old_pthread_setspecific(pthread_key_t, const void *)
    __attribute__((access(none, 2)));
__attribute__((visibility("hidden"))) int pthread_setspecific(pthread_key_t key, const void *value) {
    return old_pthread_setspecific(key, value);
}
SHIM1(int, pthread_rwlock_rdlock, GLIBC_2.2.5, pthread_rwlock_t *, rwlock)
SHIM1(int, pthread_rwlock_wrlock, GLIBC_2.2.5, pthread_rwlock_t *, rwlock)
SHIM1(int, pthread_rwlock_tryrdlock, GLIBC_2.2.5, pthread_rwlock_t *, rwlock)
SHIM1(int, pthread_rwlock_trywrlock, GLIBC_2.2.5, pthread_rwlock_t *, rwlock)
SHIM1(int, pthread_rwlock_unlock, GLIBC_2.2.5, pthread_rwlock_t *, rwlock)
SHIM2(int, pthread_rwlock_init, GLIBC_2.2.5, pthread_rwlock_t *, rwlock,
      const pthread_rwlockattr_t *, attr)
SHIM1(int, pthread_rwlock_destroy, GLIBC_2.2.5, pthread_rwlock_t *, rwlock)
SHIM2(int, pthread_setname_np, GLIBC_2.12, pthread_t, thread, const char *, name)
SHIM3(int, pthread_sigmask, GLIBC_2.2.5, int, how, const sigset_t *, set,
      sigset_t *, oldset)
SHIM3(int, pthread_getaffinity_np, GLIBC_2.3.4, pthread_t, thread,
      size_t, cpusetsize, cpu_set_t *, cpuset)

// --- semaphores ------------------------------------------------------------
SHIM3(int, sem_init, GLIBC_2.2.5, sem_t *, sem, int, pshared, unsigned int, value)
SHIM1(int, sem_destroy, GLIBC_2.2.5, sem_t *, sem)
SHIM1(int, sem_wait, GLIBC_2.2.5, sem_t *, sem)
SHIM1(int, sem_trywait, GLIBC_2.2.5, sem_t *, sem)
SHIM2(int, sem_timedwait, GLIBC_2.2.5, sem_t *, sem,
      const struct timespec *, abs_timeout)
SHIM1(int, sem_post, GLIBC_2.2.5, sem_t *, sem)
SHIM2(int, sem_getvalue, GLIBC_2.2.5, sem_t *, sem, int *, sval)

// --- misc ------------------------------------------------------------------
// fcntl64: the bundled libraries only use the int-argument commands.
FORWARD(old_fcntl, fcntl, GLIBC_2.2.5);
extern int old_fcntl(int, int, ...);
__attribute__((visibility("hidden"))) int fcntl64(int fd, int cmd, ...) {
    va_list ap;
    va_start(ap, cmd);
    long arg = va_arg(ap, long);
    va_end(ap);
    return old_fcntl(fd, cmd, arg);
}

FORWARD(old_glob64, glob64, GLIBC_2.2.5);
extern int old_glob64(const char *, int, int (*)(const char *, int), glob64_t *);
__attribute__((visibility("hidden"))) int glob64(const char *pattern, int flags,
           int (*errfunc)(const char *, int), glob64_t *pglob) {
    return old_glob64(pattern, flags, errfunc, pglob);
}

// posix_spawn_file_actions_addchdir_np has no pre-2.29 tag. SDL only uses it
// behind a runtime check and falls back when it fails, so report ENOSYS
// rather than pretending the action was added.
__attribute__((visibility("hidden"))) int posix_spawn_file_actions_addchdir_np(posix_spawn_file_actions_t *actions,
                                         const char *path) {
    (void) actions;
    (void) path;
    errno = ENOSYS;
    return ENOSYS;
}

// --- stat family -----------------------------------------------------------
// The glibc headers macro-redirect stat/fstat/lstat (and their 64 variants)
// onto *64 / *time64 names depending on the feature macros, so functions
// cannot be defined under those names directly. Define them privately and
// expose them under the real names with .set aliases at the end. The aliases
// carry the `hidden` attribute (see HIDDEN above): global for the linker, so
// the archives' references bind to them, but absent from the dynamic table.
//
// On x86-64 `struct stat` and `struct stat64` share the same layout, and the
// legacy __xstat family takes the struct-stat version number, which is 1.

FORWARD(old_xstat, __xstat, GLIBC_2.2.5);
extern int old_xstat(int, const char *, struct stat *);
FORWARD(old_lxstat, __lxstat, GLIBC_2.2.5);
extern int old_lxstat(int, const char *, struct stat *);
FORWARD(old_fxstat, __fxstat, GLIBC_2.2.5);
extern int old_fxstat(int, int, struct stat *);

int sc_stat(const char *path, struct stat *buf) {
    return old_xstat(1, path, buf);
}

int sc_lstat(const char *path, struct stat *buf) {
    return old_lxstat(1, path, buf);
}

int sc_fstat(int fd, struct stat *buf) {
    return old_fxstat(1, fd, buf);
}

int sc_stat64(const char *path, struct stat64 *buf) {
    return old_xstat(1, path, (struct stat *) buf);
}

int sc_lstat64(const char *path, struct stat64 *buf) {
    return old_lxstat(1, path, (struct stat *) buf);
}

int sc_fstat64(int fd, struct stat64 *buf) {
    return old_fxstat(1, fd, (struct stat *) buf);
}

#define EXPORT_ALIAS(alias, target) \
    __asm__(".hidden " #alias); \
    __asm__(".globl " #alias); \
    __asm__(".set " #alias "," #target);

EXPORT_ALIAS(stat, sc_stat)
EXPORT_ALIAS(lstat, sc_lstat)
EXPORT_ALIAS(fstat, sc_fstat)
EXPORT_ALIAS(stat64, sc_stat64)
EXPORT_ALIAS(lstat64, sc_lstat64)
EXPORT_ALIAS(fstat64, sc_fstat64)
