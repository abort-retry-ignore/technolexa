package mic

// Replay harness (technolexa tools/replay, 2026-12-03), not upstream: TECHO5's built-in microphone path run on raw dumps
// (/run/techo5/rawdump: the capture as read, S24_3LE, every channel), as broadcastSelected does: decode, mix,
// the built-in echo canceller while the REF channels carry the device's own playback (2026-12-06; before that
// left out: it is a no-op on recordings with the speaker silent, which all of them were), no noise reduction
// (off), leveling.
// T5_LIST: a file of "in.s24 out.wav" lines, processed in order with one leveler and one canceller, as on the device.
// T5_MIXING: center or all (default all); T5_LEVELING=off to leave it out; T5_CANCEL=off to leave out the canceller.

import (
	"bufio"
	"encoding/binary"
	"os"
	"strings"
	"testing"

	"github.com/HuskerMinion/techo5/echod/internal/config"
)

func TestT5ReplayToWAV(t *testing.T) {
	list := os.Getenv("T5_LIST")
	if list == "" {
		t.Skip("T5_LIST not set")
	}
	mixing := config.Mixing(os.Getenv("T5_MIXING"))
	if mixing == "" {
		mixing = config.MixAll
	}
	mixer, settled := NewMixer(mixing)
	lv := newLeveler()
	leveling := os.Getenv("T5_LEVELING") != "off"
	var canc *canceller
	if os.Getenv("T5_CANCEL") != "off" {
		canc = newCanceller()
	}
	period := FrameSamples * Channels * Bits / 8
	t.Logf("channels %d, mics %d, mixing %s, leveling %v, canceller %v, gain %d dB, sensitivity %d", Channels, Mics, settled,
		leveling, canc != nil, config.Get().Microphone.Gain, config.Get().Microphone.Sensitivity)
	f, err := os.Open(list)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		parts := strings.Fields(sc.Text())
		if len(parts) != 2 {
			continue
		}
		raw, err := os.ReadFile(parts[0])
		if err != nil {
			t.Fatal(err)
		}
		var out []int16
		for off := 0; off+period <= len(raw); off += period {
			block := raw[off : off+period]
			mics := Decode(block)
			frame := mixFrame(mixer, block, mics)
			if canc != nil {
				if c := canc.apply(block, cancelInput(mixer, mics, frame)); c != nil {
					frame = c
				}
			}
			frame = append([]int16(nil), frame...)
			if leveling {
				lv.applyFrom(frame, nil)
			} else {
				lv.observe(frame)
			}
			out = append(out, frame...)
		}
		if err := writeWAV(parts[1], out); err != nil {
			t.Fatal(err)
		}
		t.Logf("%s: %.1f s", parts[1], float64(len(out))/Rate)
	}
}

func writeWAV(path string, s []int16) error {
	b := make([]byte, 44+2*len(s))
	copy(b, "RIFF")
	binary.LittleEndian.PutUint32(b[4:], uint32(36+2*len(s)))
	copy(b[8:], "WAVEfmt ")
	binary.LittleEndian.PutUint32(b[16:], 16)
	binary.LittleEndian.PutUint16(b[20:], 1)
	binary.LittleEndian.PutUint16(b[22:], 1)
	binary.LittleEndian.PutUint32(b[24:], Rate)
	binary.LittleEndian.PutUint32(b[28:], Rate*2)
	binary.LittleEndian.PutUint16(b[32:], 2)
	binary.LittleEndian.PutUint16(b[34:], 16)
	copy(b[36:], "data")
	binary.LittleEndian.PutUint32(b[40:], uint32(2*len(s)))
	for i, v := range s {
		binary.LittleEndian.PutUint16(b[44+2*i:], uint16(v))
	}
	return os.WriteFile(path, b, 0o600)
}
