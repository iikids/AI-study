/**
 * Zero-dependency Web Audio API procedural sound effects synthesizer
 * for V5.1 Vibe Micro-Lessons.
 *
 * Tuned to be warm, soft, and restrained so it gently punctuates visual focus
 * shifts without ever competing with the teacher's voiceover.
 * Gracefully degrades to no-op in headless/SSR/muted environments.
 */

class VibeSfxEngine {
  private ctx: AudioContext | null = null;
  private muted = false;
  private noiseBuffer: AudioBuffer | null = null;

  private ensureContext(): AudioContext | null {
    if (this.muted || typeof window === 'undefined') return null;
    try {
      if (!this.ctx) {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext })
            .webkitAudioContext;
        if (!AudioCtx) return null;
        this.ctx = new AudioCtx();
      }
      if (this.ctx.state === 'suspended') {
        void this.ctx.resume().catch(() => {});
      }
      return this.ctx;
    } catch {
      return null;
    }
  }

  private getNoiseBuffer(ctx: AudioContext): AudioBuffer {
    if (this.noiseBuffer && this.noiseBuffer.sampleRate === ctx.sampleRate) {
      return this.noiseBuffer;
    }
    const len = Math.floor(ctx.sampleRate * 0.35);
    const buffer = ctx.createBuffer(1, len, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    let lp = 0;
    for (let i = 0; i < len; i++) {
      // Soft pink-ish filtered noise for gentle transitions
      const white = Math.random() * 2 - 1;
      lp += 0.14 * (white - lp);
      data[i] = lp * 2.2;
    }
    this.noiseBuffer = buffer;
    return buffer;
  }

  public setMuted(muted: boolean): void {
    this.muted = muted;
  }

  public isMuted(): boolean {
    return this.muted;
  }

  /** Soft damped tactile key tap (gentle acoustic click, never harsh) */
  public playKeyTap(pitchJitter = 0): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    try {
      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(520 + pitchJitter * 60, now);
      osc.frequency.exponentialRampToValueAtTime(160, now + 0.026);
      gain.gain.setValueAtTime(0.032, now);
      gain.gain.exponentialRampToValueAtTime(0.0005, now + 0.03);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.032);
    } catch {
      // ignore audio errors
    }
  }

  /** Subtle warm air-brush transition for scene crossfades */
  public playWhoosh(): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    try {
      const now = ctx.currentTime;
      const src = ctx.createBufferSource();
      src.buffer = this.getNoiseBuffer(ctx);

      const filter = ctx.createBiquadFilter();
      filter.type = 'bandpass';
      filter.Q.setValueAtTime(1.8, now);
      filter.frequency.setValueAtTime(320, now);
      filter.frequency.exponentialRampToValueAtTime(980, now + 0.14);
      filter.frequency.exponentialRampToValueAtTime(360, now + 0.28);

      const gain = ctx.createGain();
      gain.gain.setValueAtTime(0.0005, now);
      gain.gain.linearRampToValueAtTime(0.042, now + 0.1);
      gain.gain.exponentialRampToValueAtTime(0.0005, now + 0.28);

      src.connect(filter);
      filter.connect(gain);
      gain.connect(ctx.destination);
      src.start(now);
      src.stop(now + 0.3);
    } catch {
      // ignore audio errors
    }
  }

  /** Warm mellow bell harmonic for key insights / hits / reveals */
  public playDing(): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    try {
      const now = ctx.currentTime;
      const notes = [523.25, 659.25, 783.99]; // Warm C5-E5-G5 soft triad
      notes.forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        const t0 = now + i * 0.022;
        osc.frequency.setValueAtTime(freq, t0);
        gain.gain.setValueAtTime(0.0005, t0);
        gain.gain.linearRampToValueAtTime(0.028 / (i * 0.55 + 1), t0 + 0.016);
        gain.gain.exponentialRampToValueAtTime(0.0005, t0 + 0.38);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.4);
      });
    } catch {
      // ignore audio errors
    }
  }

  /** Restrained muted wooden double-tap for pitfall callouts (never harsh alarm) */
  public playAlert(): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    try {
      const now = ctx.currentTime;
      [0, 0.14].forEach((offset, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'triangle';
        const t0 = now + offset;
        osc.frequency.setValueAtTime(idx === 0 ? 340 : 260, t0);
        osc.frequency.exponentialRampToValueAtTime(idx === 0 ? 290 : 210, t0 + 0.09);

        gain.gain.setValueAtTime(0.0005, t0);
        gain.gain.linearRampToValueAtTime(0.036, t0 + 0.012);
        gain.gain.exponentialRampToValueAtTime(0.0005, t0 + 0.11);

        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.12);
      });
    } catch {
      // ignore audio errors
    }
  }

  public playNamed(name: string): void {
    const n = name.toLowerCase();
    if (n.includes('whoosh') || n.includes('swoosh') || n.includes('transition')) {
      this.playWhoosh();
    } else if (n.includes('alert') || n.includes('error') || n.includes('buzz') || n.includes('pitfall')) {
      this.playAlert();
    } else if (n.includes('key') || n.includes('type') || n.includes('tap') || n.includes('click')) {
      this.playKeyTap((Math.random() - 0.5) * 0.5);
    } else if (n.includes('ding') || n.includes('chime') || n.includes('pop') || n.includes('success') || n.includes('hit')) {
      this.playDing();
    }
  }
}

export const vibeSfx = new VibeSfxEngine();

export const playKeyTap = (pitchJitter = 0) => vibeSfx.playKeyTap(pitchJitter);
export const playWhoosh = () => vibeSfx.playWhoosh();
export const playDing = () => vibeSfx.playDing();
export const playAlert = () => vibeSfx.playAlert();
