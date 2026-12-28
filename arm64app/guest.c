// arm64 guest: real-JNIEnv JNI_OnLoad probe (2026-12-28).
// Exercises what fake VM could not: GetEnv -> FindClass ->
// RegisterNatives -> callback into Java -> NewStringUTF.
// Bits logged: 1 GetEnv 2 FindClass(String) 4 FindClass(com/peter/arm64/MainActivity)
// 8 RegisterNatives 16 callback 32 NewStringUTF
extern int __android_log_print(int,const char*,const char*,...);
typedef struct JNINativeMethod { const char* name; const char* signature; void* fnPtr; } JNINativeMethod;
// Minimal JNIEnv vtable offsets (JNI spec): FindClass=6, GetStaticMethodID=113,
// CallStaticIntMethod=116? use function-pointer table indexing instead:
typedef struct JNIEnv_ { void** table; } JNIEnv;
#define FN(env,i,type) ((type)((env)->table[i]))
// indices: 6 FindClass, 113 GetStaticMethodID, 114 CallStaticObjectMethod,
// CallStaticIntMethod=129 (plain/V/A interleaved per type), 167 NewStringUTF,
// 215 RegisterNatives
__attribute__((visibility("default"))) int peter_native_add(void* env_, void* clazz, int a, int b){
  JNIEnv* e=(JNIEnv*)env_;
  __android_log_print(4,"PeterJniEnv","peter_native_add(%d,%d) env=%p",a,b,env_);
  // Inside-native probe: FindClass app class + callback Java.
  // With real (non-proxy) env + no bootclasspath this FindClass fails
  // (boot-only); with host env-swap wrapper it must succeed.
  typedef void* (*findclass_fn)(void*,const char*);
  void* probe_cls=FN(e,6,findclass_fn)(e,"com/peter/arm64/MainActivity");
  int inside=0;
  if(probe_cls){
    inside|=1;
    typedef void* (*gsmid_fn)(void*,void*,const char*,const char*);
    void* mid=FN(e,113,gsmid_fn)(e,probe_cls,"callback","(I)I");
    if(mid){
      typedef int (*csim_fn)(void*,void*,void*,...);
      int v=FN(e,129,csim_fn)(e,probe_cls,mid,41);
      if(v==42) inside|=2;
      __android_log_print(4,"PeterJniEnv","inside callback(41)=%d",v);
    }
  } else {
    // clear pending exception (ExceptionClear=17) before returning
    typedef void (*clear_fn)(void*);
    FN(e,17,clear_fn)(e);
  }
  __android_log_print(4,"PeterJniEnv","inside bits=%d (3=full)",inside);
  return a+b+(inside==3?5:0);
}
__attribute__((visibility("default"))) long peter_native_mix(void* env, void* clazz, long j, double d, void* str){
  __android_log_print(4,"PeterJniEnv","nativeMix j=%ld d=%f str=%p",(long)j,d,str);
  return j + (long)(d*2) + (str?1000:0);
}
__attribute__((visibility("default"))) int JNI_OnLoad(void* vm, void* reserved){
  int bits=0; void* env=0;
  typedef int (*getenv_fn)(void*,void**,int);
  void** vm_table=*(void***)vm;
  __android_log_print(4,"PeterJniEnv","vm=%p table=%p getenv_fn=%p",vm,vm_table,vm_table[6]);
  getenv_fn get_env=(getenv_fn)vm_table[6];
  int rc=get_env(vm,&env,0x00010006);
  __android_log_print(4,"PeterJniEnv","GetEnv rc=%d env=%p env_table=%p",rc,env,env?*(void**)env:0);
  if(rc==0&&env) bits|=1; else { __android_log_print(6,"PeterJniEnv","GetEnv rc=%d",rc); return -1; }
  JNIEnv* e=(JNIEnv*)env;
  typedef void* (*findclass_fn)(void*,const char*);
  __android_log_print(4,"PeterJniEnv","FindClass fn=%p",e->table[6]);
  void* str_cls=FN(e,6,findclass_fn)(e,"java/lang/String");
  __android_log_print(4,"PeterJniEnv","String cls=%p",str_cls);
  if(str_cls) bits|=2;
  void* probe_cls=FN(e,6,findclass_fn)(e,"com/peter/arm64/MainActivity");
  if(probe_cls) bits|=4;
  if(probe_cls){
    JNINativeMethod m[2]={{"nativeAdd","(II)I",(void*)peter_native_add},
      {"nativeMix","(JDLjava/lang/String;)J",(void*)peter_native_mix}};
    typedef int (*reg_fn)(void*,void*,const JNINativeMethod*,int);
    __android_log_print(4,"PeterJniEnv","before RegisterNatives cls=%p fn=%p",probe_cls,(void*)peter_native_add);
    int r=FN(e,215,reg_fn)(e,probe_cls,m,2);
    __android_log_print(4,"PeterJniEnv","after RegisterNatives r=%d",r);
    if(r==0) bits|=8; else __android_log_print(6,"PeterJniEnv","RegisterNatives r=%d",r);
    typedef void* (*gsmid_fn)(void*,void*,const char*,const char*);
    __android_log_print(4,"PeterJniEnv","before GetStaticMethodID");
    void* mid=FN(e,113,gsmid_fn)(e,probe_cls,"callback","(I)I");
    __android_log_print(4,"PeterJniEnv","mid=%p",mid);
    if(mid){
      typedef int (*csim_fn)(void*,void*,void*,...);
      int v=FN(e,129,csim_fn)(e,probe_cls,mid,41);
      if(v==42) bits|=16;
      __android_log_print(4,"PeterJniEnv","callback(41)=%d",v);
    }
  }
  typedef void* (*nsu_fn)(void*,const char*);
  void* s=FN(e,167,nsu_fn)(e,"PeterJniEnvOK");
  if(s) bits|=32;
  __android_log_print(4,"PeterJniEnv","JNI_OnLoad bits=%d (63=full)",bits);
  return bits==63 ? 0x00010006 : -2;
}
