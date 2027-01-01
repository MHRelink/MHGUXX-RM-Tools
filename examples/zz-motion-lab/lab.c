#include "mod_native.h"
// Offline diagnostic only. MHGU 1.4.0, one substitution on Black Gravios.
#ifdef TRIP_RECOVERY
#define OLD_CLIP 775
#define ACTION 0x940a
#define LABEL "lab motion 775 -> 792 (3/24)"
#else
#define OLD_CLIP 793
#define ACTION 0xa10a
#define LABEL "lab motion 793 -> 792 (3/24)"
#endif
static int fired;
static void select_clip(RmCallHandle *c,const RmHostApi *a,void *u){
    (void)u;
    uint32_t actor,id,variant,clip,action;
    if(fired||a->call_arg(a,c,1,&clip)||clip!=OLD_CLIP||a->call_arg(a,c,0,&actor)||!actor||
       actor>UINT32_MAX-0xb5f8||a->guest_read_u32(a,actor+0xb5f0,&id)||id!=261||
       a->guest_read_u32(a,actor+0xb5f4,&variant)||(variant&65535)!=261||
       a->guest_read_u32(a,actor+0x73e0,&action)||(action&65535)!=ACTION)return;
    if(!a->call_set_arg(a,c,1,792)){
        fired=1;a->log(a,1,LABEL);
    }
}
RM_NATIVE_EXPORT uint32_t rmod_abi_min(void){return 17;}
RM_NATIVE_EXPORT uint32_t rmod_abi_max(void){return 17;}
RM_NATIVE_EXPORT int rmod_init(const RmHostApi *a){
    if(!a || a->version!=17 || !RM_HOST_HAS_FIELD(a,game_base) ||
       !a->game_base || !a->call_arg || !a->call_set_arg || !a->log ||
       !a->guest_read_u32 || !a->hook_add_addr)return -1;
    fired=0;
    int handle;
    return a->hook_add_addr(a,a->game_base(a)+0xafda4,RM_HOOK_BEFORE,0,select_clip,NULL,0,&handle);
}
RM_NATIVE_EXPORT void rmod_shutdown(void){}
