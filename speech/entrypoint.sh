#!/bin/sh
# Make the CUDA libraries from NVIDIA's wheels visible to CTranslate2 and ONNX Runtime.
LIBS=$(python -c "import glob, site; print(':'.join(sorted(glob.glob(site.getsitepackages()[0] + '/nvidia/*/lib'))))")
export LD_LIBRARY_PATH="$LIBS${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec uvicorn server:app --host 0.0.0.0 --port 8000
