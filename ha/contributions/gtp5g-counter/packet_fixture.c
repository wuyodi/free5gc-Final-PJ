/* Userspace fixture for the actual packet accounting function; no kernel I/O. */
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef uint64_t ktime_t;
#define NSEC_PER_SEC 1000000000ULL
#define GFP_ATOMIC 0
#define URR_VOLUME_TOVOL 1
#define URR_VOLUME_ULVOL 2
#define URR_VOLUME_DLVOL 4
#define URR_INFO_MNOP 1
#define URR_INFO_INAM 2
#define URR_INFO_MBQE 4
#define URR_METHOD_VOLUM 1
#define URR_RPT_TRIGGER_START 16
#define URR_RPT_TRIGGER_VOLTH 2
#define URR_RPT_TRIGGER_VOLQU 256
#define USAR_TRIGGER_START 16
#define USAR_TRIGGER_VOLTH 2
#define USAR_TRIGGER_VOLQU 256
#define DONT_SEND_UL_PACKET 2
#define GTP5G_ERR(...) ((void)0)
#define GTP5G_TRC(...) ((void)0)
#define GTP5G_INF(...) ((void)0)
static u64 clock_ns;
static bool cross_period;
static unsigned clock_reads;
static u64 ktime_get_real(void) {
    if (cross_period && clock_reads++ == 1) clock_ns += 10 * NSEC_PER_SEC;
    return clock_ns;
}
struct VolumeMeasurement { u64 totalVolume, uplinkVolume, downlinkVolume, totalPktNum, uplinkPktNum, downlinkPktNum; };
struct Volume { u64 totalVolume, uplinkVolume, downlinkVolume; unsigned flag; };
typedef pthread_mutex_t spinlock_t;
#define spin_lock_bh(lock) pthread_mutex_lock(lock)
#define spin_unlock_bh(lock) pthread_mutex_unlock(lock)
struct urr { spinlock_t accounting_lock; u32 id, period; struct VolumeMeasurement bytes, bytes2; u64 start_time, end_time, seid;
    unsigned info, method, trigger; struct Volume volumethreshold, volumequota; struct VolumeMeasurement consumed; };
struct usage_report { u32 urrid, trigger; struct VolumeMeasurement volmeasurement; u32 queryUrrRef; u64 start_time, end_time, seid; };
struct gtp5g_dev { int unused; };
struct pdr { void *dev; u64 seid; int urr_num; unsigned *urr_ids; };
struct far { int unused; };
struct sk_buff { int unused; };
static struct urr rule;
static struct usage_report sent[2];
static unsigned sent_count;
static bool concurrent_mode;
static _Atomic u64 total_reported;
static _Atomic bool writers_done;
static void *netdev_priv(void *p) { return p; }
static void *kzalloc(size_t size, int flags) { (void)flags; return calloc(1, size); }
static void *kcalloc(size_t n, size_t size, int flags) { (void)flags; return calloc(n, size); }
static void kfree(void *p) { free(p); }
static struct urr *find_urr_by_id(struct gtp5g_dev *g, u64 seid, unsigned id) { (void)g; (void)seid; return id == rule.id ? &rule : NULL; }
static void urr_quota_exhaust_action(struct urr *u, struct gtp5g_dev *g) { (void)u; (void)g; }
static bool pdr_addr_is_netlink(struct pdr *p) { (void)p; return false; }
static void *dev_net(void *p) { return p; }
static int netlink_send(struct pdr *p, struct far *f, struct sk_buff *s, void *n, struct usage_report *r, unsigned count) {
    (void)p; (void)f; (void)s; (void)n; assert(count <= 2);
    if (concurrent_mode) {
        for (unsigned i=0; i<count; i++) atomic_fetch_add(&total_reported, r[i].volmeasurement.totalVolume);
    } else { memcpy(sent, r, count * sizeof(*r)); sent_count = count; }
    return 0;
}
static int unix_sock_send(struct pdr *p, struct far *f, struct usage_report *r, u64 len, unsigned count) {
    assert(len == count * sizeof(*r)); return netlink_send(p, f, NULL, NULL, r, count);
}
/* FUNCTIONS */
static void query(struct urr *urr, struct usage_report *report) {
    /* QUERY */
}
static struct pdr *worker_pdr;
static struct far *worker_far;
static void *write_packets(void *unused) {
    (void)unused;
    for (unsigned i=0; i<25000; i++)
        assert(update_urr_counter_and_send_report(worker_pdr, worker_far, 1, 1, true) == 1);
    return NULL;
}
static void *read_reports(void *unused) {
    (void)unused;
    do {
        struct usage_report report;
        query(&rule, &report);
        atomic_fetch_add(&total_reported, report.volmeasurement.totalVolume);
    } while (!atomic_load(&writers_done));
    return NULL;
}
int main(void) {
    unsigned id = 1;
    struct gtp5g_dev dev;
    struct pdr pdr = {.dev=&dev, .seid=1, .urr_num=1, .urr_ids=&id};
    struct far far;
    for (unsigned phase=0; phase<2; phase++) {
      for (unsigned cross=0; cross<2; cross++) {
       for (unsigned both=0; both<2; both++) {
        clock_ns = (20 + 10*phase)*NSEC_PER_SEC;
        clock_reads = 0; cross_period = false;
        rule = (struct urr){.id=1, .period=10, .info=URR_INFO_MNOP, .method=URR_METHOD_VOLUM,
            .trigger=URR_RPT_TRIGGER_VOLTH | (both ? URR_RPT_TRIGGER_VOLQU : 0),
            .volumethreshold={.totalVolume=1000, .flag=1}, .volumequota={.totalVolume=1000, .flag=1}};
        assert(pthread_mutex_init(&rule.accounting_lock, NULL) == 0);
        struct VolumeMeasurement *current = get_usage_report_counter(&rule, false);
        struct VolumeMeasurement *previous = get_usage_report_counter(&rule, true);
        previous->totalVolume = 17;
        sent_count = 0;
        clock_reads = 0; cross_period = cross;
        assert(update_urr_counter_and_send_report(&pdr, &far, 1008, 1008, true) == 1);
        assert(sent_count == 1);
        assert(sent[0].trigger == rule.trigger);
        assert(sent[0].volmeasurement.totalVolume == 1008);
        assert(sent[0].volmeasurement.totalPktNum == 1);
        assert(current->totalVolume == 0);
        assert(previous->totalVolume == 17);
        assert(pthread_mutex_destroy(&rule.accounting_lock) == 0);
       }
      }
    }
    rule = (struct urr){.id=1, .info=URR_INFO_MNOP, .method=URR_METHOD_VOLUM,
        .trigger=URR_RPT_TRIGGER_VOLTH, .volumethreshold={.totalVolume=1000, .flag=1}};
    pthread_mutex_init(&rule.accounting_lock, NULL);
    concurrent_mode = true; cross_period = false;
    worker_pdr = &pdr; worker_far = &far;
    pthread_t writers[4], reader;
    assert(pthread_create(&reader, NULL, read_reports, NULL) == 0);
    for (unsigned i=0; i<4; i++) assert(pthread_create(&writers[i], NULL, write_packets, NULL) == 0);
    for (unsigned i=0; i<4; i++) assert(pthread_join(writers[i], NULL) == 0);
    atomic_store(&writers_done, true);
    assert(pthread_join(reader, NULL) == 0);
    struct usage_report final;
    query(&rule, &final);
    atomic_fetch_add(&total_reported, final.volmeasurement.totalVolume);
    assert(atomic_load(&total_reported) == 100000);
    assert(rule.bytes.totalVolume == 0);
    pthread_mutex_destroy(&rule.accounting_lock);
    puts("PASS: four packet writers plus query reader account for exactly 100000 bytes");
    puts("PASS: actual packet path, both period phases, crossing clock, combined threshold/quota, one report without duplicate accounting");
}
