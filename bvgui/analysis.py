"""Timeline-UAB online EPhys1 measurements."""

import numpy as np


def spectrum(samples, rate):
    values = np.asarray(samples)[-2 * rate :, 4]
    if len(values) < 2 * rate:
        return None
    frequencies = np.fft.rfftfreq(len(values), 1 / rate)
    amplitude = np.abs(np.fft.rfft(values)) / len(values)
    amplitude[1:-1] *= 2

    def band(low, high):
        # Original inclusive interval between first bins above each cutoff.
        start, stop = frequencies.searchsorted([low, high], side="right")
        return amplitude[start : stop + 1].mean()

    delta, theta = band(0.1, 3), band(4, 12)
    return (
        values,
        frequencies,
        amplitude,
        delta,
        theta,
        theta / delta if delta else np.nan,
    )


def draw_analysis(figure, result):
    values, freq, amplitude, delta, theta, ratio = result
    figure.clear()
    (trace, full), (zoom, powers) = figure.subplots(2, 2)
    trace.plot(values)
    trace.set_title("EPhys1 (V)")
    for ax in (full, zoom):
        ax.plot(freq, amplitude)
        ax.set(xlabel="Frequency (Hz)", ylabel="Amplitude")
    zoom.set_xlim(0, 20)
    powers.bar([0, 1], [delta, theta])
    powers.twinx().bar([2], [ratio], color="orange")
    powers.set_xticks([0, 1, 2], ["Delta", "Theta", "Ratio"])
    figure.canvas.draw_idle()
