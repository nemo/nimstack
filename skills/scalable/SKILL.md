---
name: scalable
description: Fix root causes instead of working around them, and push hot paths toward measured hardware limits. Only when the user invokes /scalable.
disable-model-invocation: true
---

Do the hard, right thing. Reject workarounds, embrace the pain, and fix root causes. Caching, timeouts, limits, caps are a crutch until the code is fast.

Push to the limits of physics. On hot paths and scale, never accept the first working result. Compute hardware limits in bandwidth, cycles, cores, or frame time, iterate hard until near them, and keep only measured gains. Leave cold bugfixes simple.
