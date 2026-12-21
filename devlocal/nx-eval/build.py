import os,sys
os.environ.update(CUDA_HOME='/usr/local/cuda',CUDA_PATH='/usr/local/cuda',APXINF_CUDNN_ROOT=os.path.expanduser('~/.nx16g/cudnn9'),CARGO_BUILD_JOBS='2',APXINF_NVCC_PARALLELISM='2',LD_LIBRARY_PATH='/usr/local/cuda/targets/aarch64-linux/lib:'+os.getenv('LD_LIBRARY_PATH',''))
os.execvp('bash',['bash',*sys.argv[1:]])
