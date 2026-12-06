package detect

// Replay harness (technolexa tools/replay, 2026-12-03), not upstream: TECHO5's microWakeWord detector (the daemon's model and
// feature front end, NewDetector) over WAV files, the score after every 10 ms. T5_MODELS: a folder of models
// (wake.Installed), T5_WORD: the model id (default alexa), T5_WAVS: a file listing WAVs (16 kHz mono 16-bit),
// T5_GAIN_DB: gain before scoring (default 0). Each file starts a fresh detector. Prints one JSON line per file:
// its segments where the score was at least 0.3 (start, peak time, peak, end; seconds into the file).

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"strconv"
	"strings"
	"testing"

	"github.com/HuskerMinion/techo5/echod/internal/lib/wake"
)

type t5Segment struct {
	Start, PeakAt, Peak, End float64
}

func TestT5ScoreWAVs(t *testing.T) {
	list := os.Getenv("T5_WAVS")
	if list == "" {
		t.Skip("T5_WAVS not set")
	}
	word := os.Getenv("T5_WORD")
	if word == "" {
		word = "alexa"
	}
	models, err := wake.Installed(os.Getenv("T5_MODELS"))
	if err != nil {
		t.Fatal(err)
	}
	m := wake.Pick(models, word)
	if m.ID != word {
		t.Fatalf("no model %s (picked %q)", word, m.ID)
	}
	gain := 1.0
	if g := os.Getenv("T5_GAIN_DB"); g != "" {
		db, _ := strconv.ParseFloat(g, 64)
		gain = math.Pow(10, db/20)
	}
	f, err := os.Open(list)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		path := strings.TrimSpace(sc.Text())
		if path == "" {
			continue
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		pcm := raw[44:]
		s := make([]int16, len(pcm)/2)
		for i := range s {
			v := float64(int16(binary.LittleEndian.Uint16(pcm[2*i:]))) * gain
			s[i] = int16(max(-32768, min(32767, math.Round(v))))
		}
		det, err := NewDetector(m)
		if err != nil {
			t.Fatal(err)
		}
		var segs []t5Segment
		var cur *t5Segment
		for at := 0; at+160 <= len(s); at += 160 {
			det.ProcessAudio(s[at : at+160])
			sc := det.SlidingAverage()
			now := float64(at+160) / 16000
			if sc >= 0.3 {
				if cur == nil {
					cur = &t5Segment{Start: now}
				}
				if sc > cur.Peak {
					cur.Peak, cur.PeakAt = sc, now
				}
				cur.End = now
			} else if cur != nil {
				segs = append(segs, *cur)
				cur = nil
			}
		}
		if cur != nil {
			segs = append(segs, *cur)
		}
		line, _ := json.Marshal(map[string]any{"file": path, "seconds": float64(len(s)) / 16000, "segments": segs,
			"front_end": FrontEnd(m), "model": m.ID, "gain_db": 20 * math.Log10(gain)})
		fmt.Println(string(line))
	}
}
