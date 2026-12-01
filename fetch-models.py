# Only the wake word models from techo5's own tools/fetch-inputs.py (same URLs, same pinned sha256).
import importlib.util, json, os, sys
src, out = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location('fetch_inputs', src)
fi = importlib.util.module_from_spec(spec); spec.loader.exec_module(fi)
os.makedirs(out, exist_ok=True)
for m in fi.MODELS:
    for ext in ('tflite', 'json'):
        n = '%s.%s' % (m, ext)
        fi.download_checked('%s/%s' % (fi.MODELS_REPO, n), os.path.join(out, n), fi.MODEL_SHA256[n])
for m, (path, phrase) in fi.EXTRA_MODELS.items():
    n = '%s.tflite' % m
    fi.download_checked('%s/%s' % (fi.EXTRA_MODELS_REPO, path), os.path.join(out, n), fi.MODEL_SHA256[n])
    js = os.path.join(out, '%s.json' % m)
    if not os.path.exists(js):
        with open(js, 'w') as f:
            json.dump({'wake_word': phrase, 'model': n, 'trained_languages': ['en']}, f, indent=2)
print(sorted(os.listdir(out)))
