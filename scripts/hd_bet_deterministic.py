"""Run HD-BET with deterministic GPU settings, for preprocess_all.sh -D.

Takes the same arguments as hd-bet. nnU-Net, which HD-BET runs on, turns on
cudnn.benchmark, so cuDNN picks its convolution algorithms at run time and the brain
mask can differ by a few voxels between runs on the same image. Turning that off and
asking for deterministic algorithms makes repeat runs identical at no cost in speed.
"""
import sys

import torch
from nnunetv2.inference import predict_from_raw_data

_predictor_init = predict_from_raw_data.nnUNetPredictor.__init__


def _deterministic_init(self, *args, **kwargs):
    _predictor_init(self, *args, **kwargs)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


predict_from_raw_data.nnUNetPredictor.__init__ = _deterministic_init

# nnU-Net's preprocessing workers re-import this file, so HD-BET starts only in the parent
if __name__ == '__main__':
    # warn_only: an op with no deterministic version warns in the log instead of failing the run
    torch.use_deterministic_algorithms(True, warn_only=True)
    from HD_BET.entry_point import main
    sys.argv[0] = 'hd-bet'
    sys.exit(main())
