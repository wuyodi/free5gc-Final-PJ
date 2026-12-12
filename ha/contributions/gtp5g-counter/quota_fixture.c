/* Actual quota lifecycle functions with a minimal related-PDR list and allocator. */
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define GFP_ATOMIC 0
#define GFP_KERNEL 1
#define MAX_PDR_PER_SESSION 255
#define SEID_U32ID_HEX_STR_LEN 24
#define FAR_ACTION_DROP 1
#define URR_INFO_INAM 2
#define GTP5G_WAR(...) ((void)0)
#define rcu_dereference(p) (p)
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
struct rcu_head { int unused; };
struct far { u16 action; };
struct pdr { u16 id; struct far *far; bool match; };
struct pdr_node { struct pdr *pdr; struct pdr_node *next; };
struct hlist_head { struct pdr_node *first; };
#define hlist_for_each_entry_rcu(node, head, member) for ((node)=(head)->first; (node); (node)=(node)->next)
struct gtp5g_dev { struct hlist_head *related_urr_hash; unsigned hash_size; };
struct urr { u64 seid; u32 id; bool quota_exhausted; u32 pdr_num; u16 *pdrids, *actions; unsigned info; struct rcu_head rcu_head; };
static unsigned allocations, fail_at, outstanding;
static void *kzalloc(size_t size, int flags) {
    (void)flags;
    if (++allocations == fail_at) return NULL;
    void *p = calloc(1,size); assert(p); outstanding++; return p;
}
static void kfree(void *p) { if (p) { assert(outstanding); outstanding--; free(p); } }
static void seid_urr_id_to_hex_str(u64 seid, u32 id, char *s) { (void)seid; (void)id; s[0]=0; }
static unsigned str_hashfn(char *s) { (void)s; return 0; }
static bool find_urr_id_in_pdr(struct pdr *p, u32 id) { (void)id; return p->match; }
/* FUNCTIONS */
int main(void) {
    struct far far = {.action=2};
    struct pdr pdr = {.id=7, .far=&far, .match=true};
    struct pdr_node node = {.pdr=&pdr};
    struct hlist_head head = {.first=&node};
    struct gtp5g_dev g = {.related_urr_hash=&head, .hash_size=1};
    for (unsigned failure=1; failure<=2; failure++) {
        struct urr u = {.id=1, .info=8, .pdr_num=7};
        allocations=0; fail_at=failure;
        urr_quota_exhaust_action(&u,&g);
        assert(!u.quota_exhausted && u.info==8 && u.pdr_num==7);
        assert(far.action==2 && !u.pdrids && !u.actions && outstanding==0);
    }
    fail_at=0;
    struct urr u = {.id=1, .info=8};
    for (unsigned round=0; round<64; round++) {
        urr_quota_exhaust_action(&u,&g);
        assert(u.quota_exhausted && u.info==(8|URR_INFO_INAM) && u.pdr_num==1 && far.action==FAR_ACTION_DROP);
        unsigned before=allocations;
        urr_quota_exhaust_action(&u,&g);
        assert(allocations==before && outstanding==2);
        urr_reverse_quota_exhaust_action(&u,&g);
        assert(!u.quota_exhausted && u.info==8 && far.action==2);
        assert(!u.pdrids && !u.actions && u.pdr_num==0 && outstanding==0);
        urr_reverse_quota_exhaust_action(&u,&g);
        assert(outstanding==0 && far.action==2);
    }
    struct urr *heap = kzalloc(sizeof(*heap),GFP_ATOMIC);
    heap->id=1;
    urr_quota_exhaust_action(heap,&g);
    assert(outstanding==3);
    urr_context_free(&heap->rcu_head);
    assert(outstanding==0);
    puts("PASS: both allocation failures preserve state; 64 exhaust/replenish cycles; repeated calls; exhausted URR free has no leak/double free");
}
