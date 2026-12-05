#pragma once
#include <algorithm>
#include <cstdint>
#include <string>
#include <vector>

#define JNIEXPORT
#define JNICALL
using jint = int;
using jsize = int;
using jlong = std::int64_t;
using jdouble = double;
using jboolean = unsigned char;
struct Object {};
struct Buffer : Object {
    Buffer(void* bytes, jlong size) : bytes(bytes), size(size) {}
    void* bytes;
    jlong size;
};
using jobject = Object*;
using jclass = Object*;
using jstring = std::string*;
using jobjectArray = std::vector<jobject>*;
using jlongArray = std::vector<jlong>*;
using jdoubleArray = std::vector<jdouble>*;

struct JNIEnv {
    std::string error;
    std::string output;
    void* GetDirectBufferAddress(jobject value) { return static_cast<Buffer*>(value)->bytes; }
    jlong GetDirectBufferCapacity(jobject value) { return static_cast<Buffer*>(value)->size; }
    template<class T> jsize GetArrayLength(const std::vector<T>* value) { return static_cast<jsize>(value->size()); }
    void GetLongArrayRegion(jlongArray in, jsize start, jsize count, jlong* out) {
        std::copy_n(in->begin() + start, count, out);
    }
    void GetDoubleArrayRegion(jdoubleArray in, jsize start, jsize count, jdouble* out) {
        std::copy_n(in->begin() + start, count, out);
    }
    jobject GetObjectArrayElement(jobjectArray in, jsize i) { return in->at(i); }
    jsize GetStringUTFLength(jstring input) { return static_cast<jsize>(input->size()); }
    const char* GetStringUTFChars(jstring input, jboolean*) { return input->c_str(); }
    void ReleaseStringUTFChars(jstring, const char*) {}
    jstring NewStringUTF(const char* value) { output = value; return &output; }
    jclass FindClass(const char*) { return &type; }
    void ThrowNew(jclass, const char* message) { error = message; }
    bool ExceptionCheck() const { return !error.empty(); }
    void DeleteLocalRef(jobject) {}
private:
    Object type;
};
