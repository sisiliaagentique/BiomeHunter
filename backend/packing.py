"""Lossless two-bit tile storage. Optional CUDA driver experiment includes transfers."""
import ctypes as C
import ctypes.util
import os
import statistics
import time

# Four simultaneous bit lanes via integer operations; lookups are independent of byte order.
DECODE = tuple(bytes((i & 3, (i >> 2) & 3, (i >> 4) & 3, i >> 6)) for i in range(256))


def pack_cpu(raw):
    a = raw[0::4]
    b = raw[1::4].ljust(len(a), b"\0")
    c = raw[2::4].ljust(len(a), b"\0")
    d = raw[3::4].ljust(len(a), b"\0")
    return (int.from_bytes(a, "little") | int.from_bytes(b, "little") << 2 |
            int.from_bytes(c, "little") << 4 | int.from_bytes(d, "little") << 6).to_bytes(len(a), "little")


PTX = b"""
.version 6.0
.target sm_52
.address_size 64
.visible .entry pack4(.param .u64 src, .param .u64 dst, .param .u32 n) {
.reg .pred %p;
.reg .b32 %r<12>;
.reg .b64 %rd<6>;
ld.param.u64 %rd1,[src]; ld.param.u64 %rd2,[dst]; ld.param.u32 %r1,[n];
mov.u32 %r2,%ctaid.x; mov.u32 %r3,%ntid.x; mov.u32 %r4,%tid.x;
mad.lo.u32 %r5,%r2,%r3,%r4; setp.ge.u32 %p,%r5,%r1; @%p bra done;
mul.wide.u32 %rd3,%r5,4; add.u64 %rd3,%rd1,%rd3;
ld.global.u32 %r6,[%rd3];
and.b32 %r7,%r6,3;
shr.u32 %r8,%r6,6; and.b32 %r8,%r8,12; or.b32 %r7,%r7,%r8;
shr.u32 %r8,%r6,12; and.b32 %r8,%r8,48; or.b32 %r7,%r7,%r8;
shr.u32 %r8,%r6,18; and.b32 %r8,%r8,192; or.b32 %r7,%r7,%r8;
cvt.u64.u32 %rd4,%r5; add.u64 %rd4,%rd2,%rd4; st.global.u8 [%rd4],%r7;
done: ret;
}
"""


class Cuda:
    def __init__(self, n, budget):
        self.lib = (C.WinDLL("nvcuda.dll") if os.name == "nt" else C.CDLL("libcuda.so.1"))
        self.device = C.c_int()
        self.ctx = C.c_void_p()
        self.module = C.c_void_p()
        self.fn = C.c_void_p()
        self.src, self.dst = C.c_uint64(), C.c_uint64()
        if 2*n > budget*1024**2:
            raise ValueError("VRAM budget")
        try:
            self.call("cuInit", 0)
            self.call("cuDeviceGet", C.byref(self.device), 0)
            self.call("cuDevicePrimaryCtxRetain", C.byref(self.ctx), self.device)
            self.call("cuCtxSetCurrent", self.ctx)
            self.call("cuModuleLoadData", C.byref(self.module), C.c_char_p(PTX))
            self.call("cuModuleGetFunction", C.byref(self.fn), self.module, b"pack4")
            self.call("cuMemAlloc_v2", C.byref(self.src), C.c_size_t(n+3))
            self.call("cuMemAlloc_v2", C.byref(self.dst), C.c_size_t((n+3)//4))
        except Exception:
            self.close()
            raise

    def call(self, name, *args):
        rc = getattr(self.lib, name)(*args)
        if rc:
            raise RuntimeError(f"{name} returned CUDA {rc}")

    def pack(self, raw):
        n = C.c_uint32((len(raw)+3)//4)
        src = raw.ljust(n.value*4, b"\0")
        out = C.create_string_buffer(n.value)
        self.call("cuMemcpyHtoD_v2", self.src, C.c_char_p(src), C.c_size_t(len(src)))
        args = (C.c_void_p*3)(C.addressof(self.src), C.addressof(self.dst), C.addressof(n))
        self.call("cuLaunchKernel", self.fn, (n.value+127)//128, 1, 1, 128, 1, 1, 0, None, args, None)
        self.call("cuMemcpyDtoH_v2", out, self.dst, C.c_size_t(n.value))
        return out.raw

    def close(self):
        for ptr in (self.src, self.dst):
            if ptr.value:
                self.call("cuMemFree_v2", ptr)
        if self.module.value:
            self.call("cuModuleUnload", self.module)
        if self.ctx.value:
            self.call("cuDevicePrimaryCtxRelease", self.device)


class Codec:
    def __init__(self, requested, n, budget):
        self.device = None
        self.pack = pack_cpu
        self.description = "CPU · OpenMP"
        if requested:
            try:
                self.device = Cuda(n, budget)
                raw = bytes((i*7+i//5) % 3 for i in range(n))
                if self.device.pack(raw) != pack_cpu(raw):
                    raise ValueError("CUDA parity mismatch")

                def latency(fn):
                    times = []
                    for _ in range(31):
                        t = time.perf_counter_ns()
                        fn(raw)
                        times.append(time.perf_counter_ns()-t)
                    return statistics.median(times)/1000
                cpu, gpu = latency(pack_cpu), latency(self.device.pack)
                self.description = f"Pack CPU {cpu:.1f} µs / CUDA {gpu:.1f} µs"
                if gpu < cpu*.9:
                    self.pack = self.device.pack
                    self.description += " · CUDA"
                else:
                    self.description += " · CPU"
            except (OSError, ValueError, RuntimeError, AttributeError) as e:
                self.description = f"CPU · {e}"

    @staticmethod
    def unpack(packed, n):
        return b"".join(DECODE[b] for b in packed)[:n]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.device:
            self.device.close()
