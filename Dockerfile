# syntax=docker/dockerfile:1

# AutoAIF (petmri/vascular_function), latest commit of AUTO_AIF_REF; must take --roi_method
# (1dc5b0e or later). ADD looks the ref up on every build, so unlike a cached "git clone" it
# cannot go stale. To rebuild an older image, pass the commit's full hash.
# Its own stage, so that a new commit only redoes the final copy, and the pip install only if
# its requirements changed. cupy and TensorRT are left out (not needed for inference), and only
# the names and extras (tensorflow[and-cuda]) are kept: the version floors are newer than this
# image's Python 3.10 can install.
FROM busybox:1.37 AS auto_aif
ARG AUTO_AIF_REF=dev
ADD --keep-git-dir=true https://github.com/petmri/vascular_function.git#${AUTO_AIF_REF} /vascular_function
RUN grep -q -- --roi_method /vascular_function/main_vif.py \
    && grep -viE '^(cupy|tensorrt)' /vascular_function/requirements.txt \
        | sed -E 's/[<>=!~;].*//' > /requirements.txt

# cannot do 24.04 because of freesurfer (libc6 << 2.36)
FROM nvidia/cuda:13.0.0-cudnn-devel-ubuntu22.04 AS base

ENV DEBIAN_FRONTEND="noninteractive" \
    LANG="en_US.UTF-8" \
    LC_ALL="en_US.UTF-8"

# # modified from fmriprep (https://github.com/nipreps/fmriprep/blob/master/Dockerfile)
# # Prepare environment
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
                    apt-utils \
                    autoconf \
                    build-essential \
                    bzip2 \
                    ca-certificates \
                    curl \
                    wget \
                    sudo \
                    git \
                    libasound2 \
                    libcairo-gobject2 libcairo2 libcap2 libcrypt1 libcrypt-dev \
                    libcups2 libdbus-1-3 libdrm2 libfontconfig1 libgbm1 libgdk-pixbuf2.0-0 libgl1 libglib2.0-0 \
                    libgomp1 libgstreamer-plugins-base1.0-0 libgstreamer1.0-0 libgtk-3-0 libnspr4 libnss3 libodbc1 \
                    libpam0g libpango-1.0-0 libpangocairo-1.0-0 libpangoft2-1.0-0 \
                    libsm6 libsndfile1 \
                    libuuid1 libx11-6 libx11-xcb1 libxcb-dri3-0 libxcb1 libxcomposite1 libxcursor1 libxdamage1 \
                    libxext6 libxfixes3 libxft2 libxi6 libxinerama1 libxrandr2 libxrender1 libxt6 libxtst6 libxxf86vm1 \
                    linux-libc-dev \
                    make net-tools procps zlib1g \
                    bc \
                    dc \
                    file \
                    libfontconfig1 \
                    libfreetype6 \
                    libgl1-mesa-dev \
                    libgl1-mesa-dri \
                    libglu1-mesa-dev \
                    libgomp1 \
                    libice6 \
                    libxcursor1 \
                    libxft2 \
                    libxinerama1 \
                    libxrandr2 \
                    libxrender1 \
                    libxt6 \
                    libtool \
                    lsb-release \
                    netbase \
                    pkg-config \
                    python3-pip \
                    python3-venv \
                    unzip \
                    xvfb \
                    language-pack-en \
                    libx11-dev \
                    gettext \
                    xterm \
                    x11-apps \
                    libncurses5 \
                    libegl1 \
                    csh \
                    tcsh \
                    xorg \
                    xorg-dev \
                    xserver-xorg-dev \
                    xserver-xorg-video-intel \
                    libjpeg62 \
                    libpcre2-16-0 \
                    libxcb-icccm4 \
                    libxcb-image0 \
                    libxcb-keysyms1 \
                    libxcb-render-util0 \
                    libxcb-shape0 \
                    libxcb-util1 \
                    libxcb-xinerama0 \
                    libxcb-xinput0 \
                    libxcb-xkb1 \
                    libxkbcommon-x11-0 \
                    libxss1 && \
    apt-get clean && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# ROCKETSHIP, latest commit of ROCKETSHIP_REF (looked up on every build, as for AutoAIF above).
# Its own stage, so that a new commit does not reinstall MATLAB, and all MATLAB releases share it.
# install.py builds the .venv used by -p (Python ROCKETSHIP) and copies the Gpufit MATLAB MEX files
# into external_programs. The .venv holds absolute paths, so the final image must use the same path.
# Gpufit's CUDA runtime is static, so the CUDA 13.2 build needs only a driver with CUDA 13 support
# at run time. The dummy --matlab-cmd skips the MATLAB probe, which would need a licence.
FROM base AS rocketship
ARG ROCKETSHIP_REF=dev
ARG GPUFIT_RELEASE=v1.5.1
ADD --keep-git-dir=true https://github.com/petmri/ROCKETSHIP.git#${ROCKETSHIP_REF} /opt/ROCKETSHIP/ROCKETSHIP-dev
RUN cd /opt/ROCKETSHIP/ROCKETSHIP-dev \
    && python3 install.py --no-gui --release-tag "$GPUFIT_RELEASE" --asset-id linux-x64-cuda13.2 \
        --matlab-cmd /nonexistent/matlab \
    && test -f external_programs/GpufitConstrainedMex.mexa64 \
    && rm -rf /root/.cache/pip

FROM base

# Simulate SetUpFreeSurfer.sh
ENV FSL_DIR="/opt/fsl" \
    OS="Linux" \
    FS_OVERRIDE=0 \
    FIX_VERTEX_AREA="" \
    FSF_OUTPUT_FORMAT="nii.gz" \
    FREESURFER_HOME="/usr/local/freesurfer/8.1.0"
ENV SUBJECTS_DIR="$FREESURFER_HOME/subjects" \
    FUNCTIONALS_DIR="$FREESURFER_HOME/sessions" \
    MNI_DIR="$FREESURFER_HOME/mni" \
    LOCAL_DIR="$FREESURFER_HOME/local" \
    MINC_BIN_DIR="$FREESURFER_HOME/mni/bin" \
    MINC_LIB_DIR="$FREESURFER_HOME/mni/lib" \
    MNI_DATAPATH="$FREESURFER_HOME/mni/data"
ENV PERL5LIB="$MINC_LIB_DIR/perl5/5.8.5" \
    MNI_PERL5LIB="$MINC_LIB_DIR/perl5/5.8.5" \
    PATH="$FREESURFER_HOME/bin:$FREESURFER_HOME/tktools:$MINC_BIN_DIR:$PATH"

# Installing freesurfer
COPY docker/files/freesurfer-exclude.txt /usr/local/etc/freesurfer-exclude.txt
RUN curl -sSL https://surfer.nmr.mgh.harvard.edu/pub/dist/freesurfer/8.1.0/freesurfer_ubuntu22-8.1.0_amd64.deb -o /tmp/freesurfer.deb \
    && dpkg -i /tmp/freesurfer.deb \
    && rm -f /tmp/freesurfer.deb \
    && ./${FREESURFER_HOME}/SetUpFreeSurfer.sh \
    && rm -rf /usr/local/freesurfer/8.1.0/trctrain \
    && rm -rf /usr/local/freesurfer/8.1.0/python \
    && rm -rf /usr/local/freesurfer/8.1.0/subjects \
    && rm -rf /usr/local/freesurfer/8.1.0/average \
    && rm -rf /usr/local/freesurfer/8.1.0/models \
    && if [ -f /usr/local/etc/freesurfer-exclude.txt ]; then \
        cd /usr/local/freesurfer/8.1.0 && \
        grep -v '^#' /usr/local/etc/freesurfer-exclude.txt | xargs -r rm -rf; \
    fi

# FSL
ENV FSLDIR="/opt/fsl" \
    PATH="/opt/fsl/bin:$PATH" \
    FSLOUTPUTTYPE="NIFTI_GZ" \
    FSLMULTIFILEQUIT="TRUE" \
    FSLLOCKDIR="" \
    FSLMACHINELIST="" \
    FSLREMOTECALL="" \
    FSLGECUDAQ="cuda.q" \
    LD_LIBRARY_PATH="/opt/fsl/lib:$LD_LIBRARY_PATH"

# Pinned: fast_gpu below is built against this FSL version's libraries
ARG FSL_VERSION=6.0.7.21
RUN echo "Downloading FSL ${FSL_VERSION} ..." \
    && curl -Ls https://fsl.fmrib.ox.ac.uk/fsldownloads/fslconda/releases/getfsl.sh | sh -s -- "$FSLDIR" -V "$FSL_VERSION" \
    && rm -rf /opt/fsl/data/atlases \
        /opt/fsl/data/first \
        /opt/fsl/data/mist \
        /opt/fsl/data/possum \
        /opt/fsl/data/standard/bianca \
        /opt/fsl/data/standard/tissuepriors \
        /opt/fsl/doc \
        /opt/fsl/etc/default_flobs.flobs \
        /opt/fsl/etc/fslconf \
        /opt/fsl/etc/js \
        /opt/fsl/etc/luts \
        /opt/fsl/etc/matlab \
        /opt/fsl/extras \
        /opt/fsl/include \
        /opt/fsl/python \
        /opt/fsl/refdoc \
        /opt/fsl/tcl \
        /opt/fsl/bin/FSLeyes

# GPU build of FSL FAST (petmri/fsl-fast4-gpu). With --gpu --gpuraster its output is identical
# to fast; without a usable GPU it warns and runs on the CPU. Override with -e FAST_CMD=fast.
# FSL's licence requires the source to travel with the binary, so fast4-src.tar.gz is kept.
ARG FAST_GPU_VERSION=v0.1.0
RUN curl -sSL "https://github.com/petmri/fsl-fast4-gpu/releases/download/${FAST_GPU_VERSION}/fast_gpu-${FAST_GPU_VERSION}-linux-x86_64.tar.gz" \
        | tar -xz -C /opt \
    && mv /opt/fast_gpu-${FAST_GPU_VERSION}-linux-x86_64 /opt/fast_gpu \
    && mv /opt/fast_gpu/fast_gpu "$FSLDIR/bin/fast_gpu" \
    && ! ldd "$FSLDIR/bin/fast_gpu" | grep "not found"
ENV FAST_CMD="fast_gpu --gpu --gpuraster"

# ANTs 2.6.2
ENV ANTSPATH="/opt/ants/bin"
ENV PATH="${ANTSPATH}:$PATH"
WORKDIR /opt/ants
RUN curl -sSL "https://github.com/ANTsX/ANTs/releases/download/v2.6.2/ants-2.6.2-ubuntu-22.04-X64-gcc.zip" -o ants.zip \
    && unzip ants.zip \
    && mv ants-2.6.2/* . \
    && rmdir ants-2.6.2 \
    && rm ants.zip

WORKDIR /
# HD-BET weights (the package is installed with the other Python deps below). HD-BET looks
# for them under ~/hd-bet_params, which is patched to / below so any --user can find them.
RUN mkdir -p /hd-bet_params/release_2.0.0 \
    && chmod -R 777 /hd-bet_params/release_2.0.0 \
    && cd /hd-bet_params/release_2.0.0 \
    && curl -sSLo /hd-bet_params/release_v1.5.0.zip "https://zenodo.org/records/14445620/files/release_v1.5.0.zip?download=1" \
    && unzip /hd-bet_params/release_v1.5.0.zip -d /hd-bet_params/release_2.0.0 \
    && rm /hd-bet_params/release_v1.5.0.zip && chmod -R 777 /hd-bet_params/release_2.0.0

# MATLAB
# Install patched glibc - See https://github.com/mathworks/build-glibc-bz-19329-patch
# Note: base-dependencies.txt includes libcrypt-dev and linux-libc-dev to enable installation of patched -dev packages
# WORKDIR /packages
# RUN apt-get update && apt-get clean && apt-get autoremove && \
#     wget -q https://github.com/mathworks/build-glibc-bz-19329-patch/releases/download/ubuntu-focal/all-packages.tar.gz && \
#     tar -x -f all-packages.tar.gz \
#     --exclude glibc-*.deb \
#     --exclude libc6-dbg*.deb
# RUN apt-get install ./*.deb && \
#     rm -fr /packages
# WORKDIR /

# Copyright 2019 - 2022 The MathWorks, Inc.

# To specify which MATLAB release to install in the container, edit the value of the MATLAB_RELEASE argument.
# Use lower case to specify the release, for example: ARG MATLAB_RELEASE=r2021b
ARG MATLAB_RELEASE=r2023a

# When you start the build stage, this Dockerfile by default uses the Ubuntu-based matlab-deps image.
# To check the available matlab-deps images, see: https://hub.docker.com/r/mathworks/matlab-deps
# FROM mathworks/matlab-deps:${MATLAB_RELEASE}

# Declare the global argument to use at the current build stage
ARG MATLAB_RELEASE

# Install mpm dependencies & tini
RUN apt-get update \
    && apt-get install --no-install-recommends --yes \
    tini \
    && apt-get clean \
    && apt-get autoremove \
    && rm -rf /var/lib/apt/lists/*

# Run mpm to install MATLAB in the target location and delete the mpm installation afterwards.
# If mpm fails to install successfully then output the logfile to the terminal, otherwise cleanup.
RUN wget -q https://www.mathworks.com/mpm/glnxa64/mpm \
    && chmod +x mpm \
    && ./mpm install \
    --release=${MATLAB_RELEASE} \
    --destination=/opt/matlab \
    --products MATLAB Curve_Fitting_Toolbox Parallel_Computing_Toolbox Statistics_and_Machine_Learning_Toolbox \
        Image_Processing_Toolbox Optimization_Toolbox \
    || (echo "MPM Installation Failure. See below for more information:" && cat /tmp/mathworks_root.log && false) \
    && rm -f mpm /tmp/mathworks_root.log \
    && ln -s /opt/matlab/bin/matlab /usr/local/bin/matlab \
    && rm /opt/matlab/sys/os/glnxa64/libstdc++*
ENV LD_LIBRARY_PATH=${LD_LIBRARY_PATH}:/opt/matlab/extern/bin/glnxa64:/opt/matlab/sys/os/glnxa64

# Add "matlab" user and grant sudo permission.
RUN adduser --shell /bin/bash --disabled-password --gecos "" matlab \
    && echo "matlab ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/matlab \
    && chmod 0440 /etc/sudoers.d/matlab

# Python packages for DCEPrep, HD-BET and AutoAIF, resolved together so that none of them
# upgrades a package out from under another. numba-cuda gives iNESMA_GPU.py's numba.cuda
# CUDA 13 support (numba's built-in CUDA target stops at CUDA 12).
ARG HD_BET_VERSION=2.0.1
COPY requirements.txt /opt/DCEPrep/requirements.txt
COPY --from=auto_aif /requirements.txt /opt/auto-aif-requirements.txt
RUN python3 -m pip install --no-cache-dir \
        -r /opt/DCEPrep/requirements.txt \
        -r /opt/auto-aif-requirements.txt \
        "hd-bet==${HD_BET_VERSION}" \
        "numba-cuda[cu13]" \
    && hd_bet_paths=$(python3 -c "import importlib.util as u; print(u.find_spec('HD_BET.paths').origin)") \
    && sed -i "s|os.path.expanduser('~')|'/'|" "$hd_bet_paths" \
    && python3 -c "from HD_BET.paths import folder_with_parameter_files as f; assert f == '/hd-bet_params/release_2.0.0', f"

# Writable by whatever --user the container runs as
ENV MPLCONFIGDIR="/tmp/matplotlib" \
    NUMBA_CACHE_DIR="/tmp/numba_cache"

ENV ROCKETSHIP_PATH="/opt/ROCKETSHIP/ROCKETSHIP-dev"
ENV GPUFIT_PATH="$ROCKETSHIP_PATH/external_programs" \
    GPUFIT_M_PATH="$ROCKETSHIP_PATH/external_programs"
COPY --from=rocketship /opt/ROCKETSHIP /opt/ROCKETSHIP
COPY --from=auto_aif /vascular_function /opt/vascular_function

WORKDIR /opt/DCEPrep
COPY . .
