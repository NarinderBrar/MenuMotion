/** Source-compatible SFC32: four 32-bit words, 20 warm-up draws.
 * Uniform output is [0, 1); Box–Muller caches the second normal draw.
 * Integer operations are specified by ECMAScript; transcendental functions can
 * differ slightly between engines. This generator is not cryptographic.
 */
export function makeRng(seed: number) {
  if (!Number.isInteger(seed) || seed < 0 || seed > 0xffffffff)
    throw new RangeError("seed must be a uint32");
  let a = 0x9e3779b9 ^ seed;
  let b = 0x243f6a88 + Math.imul(seed, 7);
  let c = 0xb7e15162 ^ Math.imul(seed, 13);
  let d = seed | 0x1234;
  function next(): number {
    a >>>= 0;
    b >>>= 0;
    c >>>= 0;
    d >>>= 0;
    let t = (a + b) | 0;
    a = b ^ (b >>> 9);
    b = (c + (c << 3)) | 0;
    c = (c << 21) | (c >>> 11);
    d = (d + 1) | 0;
    t = (t + d) | 0;
    c = (c + t) | 0;
    return (t >>> 0) / 4294967296;
  }
  for (let i = 0; i < 20; i++) next();
  let spare = 0;
  let hasSpare = false;
  function gaussian(): number {
    if (hasSpare) {
      hasSpare = false;
      return spare;
    }
    let u = next();
    while (u < 1e-12) u = next();
    const w = next();
    const radius = Math.sqrt(-2 * Math.log(u));
    spare = radius * Math.sin(2 * Math.PI * w);
    hasSpare = true;
    return radius * Math.cos(2 * Math.PI * w);
  }
  return { next, gaussian };
}
