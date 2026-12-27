"""DLLs CUDA que o app baixa sob demanda. Gerado por scripts/update_cuda_manifest.py; não edite."""
from __future__ import annotations

from typing import NamedTuple


class CudaFile(NamedTuple):
    path: str        # caminho dentro do wheel e da pasta de instalação
    url: str         # wheel oficial da NVIDIA no PyPI
    offset: int      # início dos dados compactados (deflate) dentro do wheel
    packed: int      # bytes compactados, o que é baixado
    size: int        # bytes depois de descompactar
    sha256: str      # hash da DLL descompactada


PACKAGES = (
    "nvidia-cuda-runtime-cu12==12.8.90",
    "nvidia-cublas-cu12==12.8.4.1",
    "nvidia-cudnn-cu12==9.10.2.21",
)

FILES = (
    CudaFile(
        "nvidia/cuda_runtime/bin/cudart64_12.dll",
        "https://files.pythonhosted.org/packages/30/a5/a515b7600ad361ea14bfa13fb4d6687abf500adc270f19e89849c0590492/nvidia_cuda_runtime_cu12-12.8.90-py3-none-win_amd64.whl",  # noqa: E501
        249, 174306, 573952,
        "c2c9a9c22a9bcba90e261825968836787b331038047a26770cffb7a583c28344",
    ),
    CudaFile(
        "nvidia/cublas/bin/cublas64_12.dll",
        "https://files.pythonhosted.org/packages/70/61/7d7b3c70186fb651d0fbd35b01dbfc8e755f69fd58f817f3d0f642df20c3/nvidia_cublas_cu12-12.8.4.1-py3-none-win_amd64.whl",  # noqa: E501
        231, 87582605, 113716224,
        "9513540e4ec4c51ee9e7304138c2cc255c29a8c181f9e80c38efa25738becd99",
    ),
    CudaFile(
        "nvidia/cublas/bin/cublasLt64_12.dll",
        "https://files.pythonhosted.org/packages/70/61/7d7b3c70186fb651d0fbd35b01dbfc8e755f69fd58f817f3d0f642df20c3/nvidia_cublas_cu12-12.8.4.1-py3-none-win_amd64.whl",  # noqa: E501
        87582901, 479761993, 674667520,
        "b199d1ff892a81b7fd3d57ba1781549609b41500b36008fef326038393ad46c7",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        60, 120391, 266288,
        "9edbcdff73b0af070eb160b2ce66e59feca04aa017351d8eedcc5e8e149967d2",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn_cnn64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        205921769, 3169931, 4618272,
        "3f03dec3b81f137f049e1d1c06ff469248eef54ff9424b3b9045fc0f69559d1a",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn_engines_precompiled64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        209091780, 355381603, 513926688,
        "ebc2c1f74366b029a4350f7f9a3b109ccd5aa9b4ae02527950793dd29f7b74fb",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn_engines_runtime_compiled64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        564473468, 11338925, 20201008,
        "93ab6351ca0f2b6ca842f83d284e56c427525778c14657229801a13cf8121bd8",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn_graph64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        575812459, 913092, 2420256,
        "a933efeb280a3252297f92d79f7e83003bcbc6f665872d11645d1dbbab9cb598",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn_heuristic64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        576725621, 20311373, 56823328,
        "458175f12771a35de0ea39c04250d727c2424d42a7ffe0bc987ae81204748fba",
    ),
    CudaFile(
        "nvidia/cudnn/bin/cudnn_ops64_9.dll",
        "https://files.pythonhosted.org/packages/3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",  # noqa: E501
        597037058, 95909382, 126508576,
        "851d8f4191a24b322b0be738d191a3159455f0da4db47a19f5cc7ad6e55edf61",
    ),
)
