'use strict';
class StochasticaBeaconProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.B = 512;
    this.setBank([650, 850, 1050, 1250, 1450, 1650, 1850, 2050, 2250]);
    this.port.onmessage = event => {
      if (event.data && event.data.bank) this.setBank(event.data.bank);
    };
  }

  setBank(frequencies) {
    this.F = frequencies.length;
    this.cw = new Float64Array(this.F);
    this.sw = new Float64Array(this.F);
    for (let k = 0; k < this.F; k++) {
      const w = 2 * Math.PI * frequencies[k] / sampleRate;
      this.cw[k] = Math.cos(w);
      this.sw[k] = Math.sin(w);
    }
    this.reset();
  }

  reset() {
    this.cr = new Float64Array(this.F).fill(1);
    this.ci = new Float64Array(this.F);
    this.re = new Float64Array(this.F);
    this.im = new Float64Array(this.F);
    this.n = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    for (let i = 0; i < channel.length; i++) {
      const value = channel[i];
      for (let k = 0; k < this.F; k++) {
        this.re[k] += value * this.cr[k];
        this.im[k] += value * this.ci[k];
        const nextReal = this.cr[k] * this.cw[k] - this.ci[k] * this.sw[k];
        this.ci[k] = this.cr[k] * this.sw[k] + this.ci[k] * this.cw[k];
        this.cr[k] = nextReal;
      }
      this.n++;
      if (this.n >= this.B) {
        const magnitudes = new Array(this.F);
        for (let k = 0; k < this.F; k++) {
          magnitudes[k] = 2 * Math.hypot(this.re[k], this.im[k]) / this.n;
        }
        this.port.postMessage({ t: currentTime + (i + 1) / sampleRate, m: magnitudes });
        this.reset();
      }
    }
    return true;
  }
}
registerProcessor('stochastica-beacon', StochasticaBeaconProcessor);
