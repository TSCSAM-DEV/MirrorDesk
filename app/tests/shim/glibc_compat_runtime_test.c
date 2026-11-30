/* Calls a representative set of the shim wrappers the way the SDL/FFmpeg
 * archives do (through the PLT) and checks results. Any self-bound wrapper
 * loops forever, so the whole test is run under a timeout. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <math.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <wchar.h>

static int failures;
#define CHECK(cond, msg) do { if (!(cond)) { printf("FAIL: %s\n", msg); failures++; } } while (0)

static pthread_once_t once = PTHREAD_ONCE_INIT;
static int once_ran;
static void once_fn(void) { once_ran++; }
static pthread_key_t key;
static void key_dtor(void *v) { (void) v; }
static sem_t sem;
static void *thread_fn(void *arg) { return arg; }

int main(void) {
    int (*volatile fp)(void) = NULL; (void) fp;

    /* math (double + float), via function pointers so nothing is folded */
    double (*volatile p_exp)(double) = exp;
    double (*volatile p_fmod)(double, double) = fmod;
    double (*volatile p_hypot)(double, double) = hypot;
    float (*volatile p_powf)(float, float) = powf;
    CHECK(p_exp(1.0) > 2.71 && p_exp(1.0) < 2.72, "exp(1)");
    CHECK(p_fmod(7.0, 4.0) == 3.0, "fmod(7,4)");
    CHECK(p_hypot(3.0, 4.0) == 5.0, "hypot(3,4)");
    CHECK(p_powf(2.0f, 10.0f) > 1023.9f && p_powf(2.0f, 10.0f) < 1024.1f, "powf(2,10)");

    /* strtol / sscanf: the exact ones scrcpy's str.c uses */
    long (*volatile p_strtol)(const char *, char **, int) = strtol;
    char *end; long v = p_strtol("42abc", &end, 10);
    CHECK(v == 42 && *end == 'a', "strtol 42abc");
    v = p_strtol("0x1F", &end, 16);
    CHECK(v == 31, "strtol 0x1F");
    int got = 0, n;
    n = sscanf("7 8", "%d %d", &got, &got);
    CHECK(n == 2 && got == 8, "sscanf two ints");

    /* strlcpy / strlcat */
    char buf[8];
    size_t (*volatile p_strlcpy)(char *, const char *, size_t) = strlcpy;
    size_t (*volatile p_strlcat)(char *, const char *, size_t) = strlcat;
    CHECK(p_strlcpy(buf, "abcdefg", sizeof buf) == 7 && strlen(buf) == 7, "strlcpy fits");
    CHECK(p_strlcpy(buf, "abcdefghij", sizeof buf) == 10 && strlen(buf) == 7, "strlcpy truncates");
    p_strlcpy(buf, "ab", sizeof buf);
    CHECK(p_strlcat(buf, "cdef", sizeof buf) == 6 && strcmp(buf, "abcdef") == 0, "strlcat");

    /* pthread: mutexattr is the exact call scrcpy hangs in */
    pthread_mutexattr_t mattr;
    CHECK(pthread_mutexattr_init(&mattr) == 0, "pthread_mutexattr_init");
    CHECK(pthread_mutexattr_settype(&mattr, PTHREAD_MUTEX_ERRORCHECK) == 0, "mutexattr_settype");
    CHECK(pthread_mutexattr_destroy(&mattr) == 0, "mutexattr_destroy");

    pthread_mutex_t mx = PTHREAD_MUTEX_INITIALIZER;
    CHECK(pthread_mutex_trylock(&mx) == 0, "mutex_trylock");
    pthread_mutex_unlock(&mx);

    CHECK(pthread_key_create(&key, key_dtor) == 0, "key_create");
    CHECK(pthread_setspecific(key, &got) == 0, "setspecific");
    CHECK(pthread_getspecific(key) == &got, "getspecific");
    CHECK(pthread_key_delete(key) == 0, "key_delete");

    pthread_t th;
    CHECK(pthread_create(&th, NULL, thread_fn, (void *) 0x1234) == 0, "pthread_create");
    void *ret = NULL;
    CHECK(pthread_join(th, &ret) == 0 && ret == (void *) 0x1234, "pthread_join value");
    CHECK(pthread_create(&th, NULL, thread_fn, NULL) == 0, "pthread_create 2");
    CHECK(pthread_detach(th) == 0, "pthread_detach");
    pthread_once(&once, once_fn);
    pthread_once(&once, once_fn);
    CHECK(once_ran == 1, "pthread_once runs once");

    pthread_rwlock_t rw = PTHREAD_RWLOCK_INITIALIZER;
    CHECK(pthread_rwlock_rdlock(&rw) == 0, "rwlock_rdlock");
    CHECK(pthread_rwlock_unlock(&rw) == 0, "rwlock_unlock");
    CHECK(pthread_rwlock_destroy(&rw) == 0, "rwlock_destroy");

    /* semaphores */
    CHECK(sem_init(&sem, 0, 0) == 0, "sem_init");
    CHECK(sem_post(&sem) == 0, "sem_post");
    CHECK(sem_wait(&sem) == 0, "sem_wait");
    int sval = -1; sem_getvalue(&sem, &sval);
    CHECK(sval == 0, "sem_getvalue");
    CHECK(sem_destroy(&sem) == 0, "sem_destroy");

    /* dlopen / stat */
    void *h = dlopen(NULL, RTLD_NOW);
    CHECK(h != NULL, "dlopen(NULL)");
    CHECK(dlsym(h, "printf") == (void *) printf, "dlsym printf");
    CHECK(dlclose(h) == 0, "dlclose");
    struct stat st;
    CHECK(stat("/etc/hostname", &st) == 0 && st.st_size > 0, "stat");
    struct stat64 st64;
    CHECK(stat64("/etc/hostname", &st64) == 0 && st64.st_size == st.st_size, "stat64");
    CHECK(fstat(1, &st) == 0, "fstat");

    printf("%s (%d failures)\n", failures ? "FAILED" : "ALL SHIM CALLS OK", failures);
    return failures ? 1 : 0;
}
