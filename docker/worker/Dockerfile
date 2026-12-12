ARG KALI_IMAGE=kalilinux/kali-rolling@sha256:256893c92bbd289b07d9ef8a62e75f9c7cb3d9e570fb3d3725b2e86b9acd5728
FROM ${KALI_IMAGE} AS worker-base
ARG KALI_MIRROR=http://kali.download/kali
ENV DEBIAN_FRONTEND=noninteractive TZ=Asia/Shanghai PYTHONUNBUFFERED=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
COPY curated-packages.txt /opt/muteki/curated-packages.txt
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    rm -f /etc/apt/apt.conf.d/docker-clean && \
    sed -i "s|http://http.kali.org/kali/|${KALI_MIRROR%/}/|g" /etc/apt/sources.list.d/kali.sources && \
    printf '%s\n' 'Acquire::Retries "2";' 'Acquire::http::Pipeline-Depth "0";' 'Acquire::http::Timeout "20";' 'Acquire::https::Timeout "20";' 'Binary::apt::APT::Keep-Downloaded-Packages "true";' 'Acquire::IndexTargets::deb::Contents-deb::DefaultEnabled "false";' 'Acquire::IndexTargets::deb::Contents-deb-legacy::DefaultEnabled "false";' > /etc/apt/apt.conf.d/99muteki && \
    echo 'wireshark-common wireshark-common/install-setuid boolean false' | debconf-set-selections && \
    packages="$(sed '/^#/d; /^$/d' /opt/muteki/curated-packages.txt | tr '\n' ' ')" && \
    attempt=1 && \
    until timeout 900 apt-get update && timeout 900 apt-get install -y --no-install-recommends --download-only $packages; do \
      if [ "$attempt" -ge 8 ]; then echo "apt download failed after $attempt attempts" >&2; exit 1; fi; \
      attempt=$((attempt + 1)); echo ">> apt download retry $attempt/8" >&2; sleep 10; \
    done && \
    apt-get install -y --no-install-recommends --no-download $packages && \
    for pkg in subfinder httpx-toolkit dnsx katana dalfox gitleaks; do \
      apt-get install -y --no-install-recommends "$pkg" || echo ">> optional recon package $pkg unavailable on mirror"; \
    done && \
    mkdir -p /opt/muteki && dpkg-query -W -f='${Package}\t${Version}\t${Architecture}\n' > /opt/muteki/packages.tsv
RUN useradd -m -s /bin/bash kali && \
    printf 'kali ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/muteki-worker && chmod 0440 /etc/sudoers.d/muteki-worker && \
    shell_path="$(command -v chromium-headless-shell)" && test -n "$shell_path" && \
    ln -s "$shell_path" /usr/bin/chromium && chromium --version && \
    mkdir -p /home/kali/workspace /run/muteki/control /run/muteki/accounts && \
    chown -R kali:kali /home/kali/workspace /run/muteki && chmod 0755 /home/kali

FROM worker-base AS node-base
ARG TARGETARCH
ARG NODE_VERSION=24.14.0
ARG NODE_MIRROR=https://nodejs.org/dist
RUN case "$TARGETARCH" in amd64) arch=x64;; arm64) arch=arm64;; *) exit 2;; esac && \
    archive="node-v${NODE_VERSION}-linux-${arch}.tar.xz" && \
    curl -fsSL --retry 3 "${NODE_MIRROR}/v${NODE_VERSION}/${archive}" -o "/tmp/${archive}" && \
    curl -fsSL --retry 3 "${NODE_MIRROR}/v${NODE_VERSION}/SHASUMS256.txt" -o /tmp/node-shasums && \
    cd /tmp && grep "  ${archive}$" node-shasums | sha256sum -c - && \
    tar -xJf "$archive" -C /usr/local --strip-components=1 && \
    rm "$archive" node-shasums && node --version

# The engine runtime is a build of the vendored source, not an npm install
# (MANIFEST K3/K5). `docker/worker/build.sh` and the release workflow stage
# `.pi-source/` with exactly the layout pi-build.sh expects.
FROM node-base AS pi-source
COPY .pi-source/ /opt/muteki/pi-source/
RUN sh /opt/muteki/pi-source/pi-kernel/scripts/pi-build.sh && \
    rm -rf /opt/muteki/pi-source/pi-kernel/pi-home/build && \
    /opt/muteki/pi-source/pi-kernel/pi-home/bin/pi --version

FROM node-base AS knowledge
COPY wordlists/ctf-micro/ /usr/share/wordlists/ctf-micro/
RUN set -eu; \
    fetch() { target="$1"; repo="$2"; revision="$3"; \
      git init -q "$target"; git -C "$target" remote add origin "$repo"; \
      git -C "$target" sparse-checkout set --no-cone '/*' '!*.png' '!*.jpg' '!*.jpeg' '!*.gif' '!*.mp4' '!*.pdf' '!*.zip' '!*.gz' '!*.jar' '!*.exe' '!*.dll' '!*.so'; \
      git -C "$target" fetch --filter=blob:none --depth=1 origin "$revision"; \
      git -C "$target" checkout --detach FETCH_HEAD; rm -rf "$target/.git"; \
      printf '%s\t%s\n' "$repo" "$revision" >> /opt/muteki/knowledge-commits.tsv; }; \
    fetch /home/kali/knowledges/PayloadsAllTheThings https://github.com/swisskyrepo/PayloadsAllTheThings.git 3ac27901c711bdf3f5b65a7b1d1820a1f65bd09a; \
    fetch /home/kali/knowledges/InternalAllTheThings https://github.com/swisskyrepo/InternalAllTheThings.git 203bb0c0b290bf7c9158c32d43523b8d66f292c1; \
    fetch /home/kali/pocs/Awesome-POC https://github.com/Threekiii/Awesome-POC.git 0f9e22b660cb1ea12c1c3668f9128d93e08da412; \
    fetch /home/kali/pocs/vulhub https://github.com/vulhub/vulhub.git 8fd63916f7a8711e2e01dda0d27237e4d6175d38; \
    fetch /home/kali/.local/nuclei-templates https://github.com/projectdiscovery/nuclei-templates.git 883c2a69abe7560f469e737260322bd05888e887; \
    find /home/kali/knowledges /home/kali/pocs /home/kali/.local/nuclei-templates -type f | sort > /home/kali/KNOWLEDGE_INDEX.txt

# The same retrieval the kernel ships (`pi-kernel/rag`), over the corpora above:
# one FTS5 index built with the image's own node, absolute paths so a hit opens
# directly, and no network at query time. The `knowledge` stage therefore starts
# from `node-base` — it copies only the index and the corpora onward.
ARG WORKER_KNOWLEDGE_INDEX=1
COPY .pi-source/pi-kernel/rag/build-index.mjs /opt/muteki/rag/build-index.mjs
RUN set -eu; \
    mkdir -p /home/kali/knowledge; \
    if [ "$WORKER_KNOWLEDGE_INDEX" = "1" ]; then \
      node /opt/muteki/rag/build-index.mjs \
        --root /home/kali/knowledges \
        --root /home/kali/pocs \
        --root /home/kali/.local/nuclei-templates \
        --label worker \
        --paths absolute \
        --out /home/kali/knowledge/index.sqlite; \
    fi

# The CTF knowledge base (`pi-kernel/RAG.md`) is a host corpus, not something to
# fetch: `docker/worker/build.sh` passes it as the named build context
# `ctf-kb-src`, and a caller that has none (CI, another machine) passes an empty
# directory with WORKER_CTF_KB=0. It is indexed at the path it will live at.
#
# The whole tree ships: wordlists and binaries are never a search hit, but a
# Worker that is told to run a wordlist needs the file, not an index entry. The
# corpus is indexed without `wordlists` (2.2 GB of tokens that would only dilute
# ranking), while the files stay readable at `/home/kali/ctf-kb`. Set
# WORKER_CTF_KB_PRUNE=1 to go back to the pruned image (~4.6 GB smaller) for a
# deployment that must stay lean.
FROM node-base AS ctf-kb
ARG WORKER_CTF_KB=1
ARG WORKER_CTF_KB_PRUNE=0
COPY .pi-source/pi-kernel/rag/build-index.mjs .pi-source/pi-kernel/rag/prune-indexed.mjs /opt/muteki/rag/
COPY --from=ctf-kb-src / /home/kali/ctf-kb/
RUN set -eu; \
    mkdir -p /home/kali/knowledge; \
    if [ "$WORKER_CTF_KB" = "1" ]; then \
      node /opt/muteki/rag/build-index.mjs \
        --root /home/kali/ctf-kb \
        --label ctf-kb \
        --exclude wordlists \
        --paths absolute \
        --out /home/kali/knowledge/ctf-kb.sqlite; \
      if [ "$WORKER_CTF_KB_PRUNE" = "1" ]; then \
        node /opt/muteki/rag/prune-indexed.mjs \
          /home/kali/knowledge/ctf-kb.sqlite /home/kali/ctf-kb; \
      fi; \
    fi

# The project's own CTF notes (`pi-kernel/kb`, corpus `project-kb`) are part of
# the source, not a host corpus, so every image carries them: a CI build with no
# ctf-kb context still gets this one. They are indexed at the path they ship at.
FROM node-base AS project-kb
ARG WORKER_PROJECT_KB=1
COPY .pi-source/pi-kernel/kb /opt/pi-kernel/kb
COPY .pi-source/pi-kernel/rag/build-index.mjs /opt/muteki/rag/build-index.mjs
RUN set -eu; \
    mkdir -p /home/kali/knowledge; \
    if [ "$WORKER_PROJECT_KB" = "1" ]; then \
      node /opt/muteki/rag/build-index.mjs \
        --root /opt/pi-kernel/kb \
        --label project-kb \
        --paths absolute \
        --out /home/kali/knowledge/project-kb.sqlite; \
    fi

FROM node-base AS final
ARG TARGETARCH
ARG NPM_REGISTRY=https://registry.npmjs.org
ARG WORKER_KNOWLEDGE_INDEX=1
ARG WORKER_CTF_KB=1
ARG WORKER_PROJECT_KB=1
COPY engines.json minimum_versions.json capabilities.py /opt/muteki/
RUN python3 /opt/muteki/capabilities.py --check-pins
RUN --mount=type=cache,target=/root/.npm \
    npm install -g npm@11.20.0 --registry "$NPM_REGISTRY" && \
    npm install -g --registry "$NPM_REGISTRY" --foreground-scripts --loglevel=info \
      --fetch-timeout=120000 --fetch-retries=2 \
      --allow-scripts=agent-browser,@google/genai,protobufjs \
      agent-browser@0.41.0 playwright@1.64.1 && \
    npm list -g --depth=0 --json > /opt/muteki/npm-packages.json
# Upstream Muteki fetched Cursor, OMP and Grok from their own release channels
# here; those engines have no descriptor in this build, so their version lookups
# would fail (MANIFEST K3/K5).
# The engine itself comes from the `pi-source` stage: `engines.json` declares the
# version the image must satisfy, not an npm package to install.
COPY --from=pi-source /opt/muteki/pi-source/pi-kernel/pi-home /opt/pi-kernel/pi-home
# `node-path` records the node a build ran on so a packaged bundle can carry its
# own runtime. The source build ran on the builder's node, which means nothing
# here, so point the launcher at this image's node instead.
RUN mkdir -p /opt/pi-kernel/pi-home/agent /opt/pi-kernel/pi-home/tmp && \
    printf '%s\n' "$(dirname -- "$(command -v node)")" > /opt/pi-kernel/pi-home/node-path && \
    chown -R kali:kali /opt/pi-kernel/pi-home/agent /opt/pi-kernel/pi-home/tmp && \
    chmod 0700 /opt/pi-kernel/pi-home/agent /opt/pi-kernel/pi-home/tmp && \
    ln -sfn /opt/pi-kernel/pi-home/bin/pi /usr/local/bin/pi && \
    pi --version
USER kali
USER root
COPY --from=knowledge /home/kali/knowledges/ /home/kali/knowledges/
COPY --from=knowledge /home/kali/pocs/ /home/kali/pocs/
COPY --from=knowledge /home/kali/.local/nuclei-templates/ /home/kali/.local/nuclei-templates/
COPY --from=knowledge /home/kali/KNOWLEDGE_INDEX.txt /home/kali/KNOWLEDGE_INDEX.txt
COPY --from=knowledge /home/kali/knowledge/ /home/kali/knowledge/
COPY --from=ctf-kb /home/kali/ctf-kb/ /home/kali/ctf-kb/
COPY --from=ctf-kb /home/kali/knowledge/ /home/kali/knowledge/
# The project's own notes and their index: always present, whatever the host had.
COPY --from=project-kb /opt/pi-kernel/kb/ /opt/pi-kernel/kb/
COPY --from=project-kb /home/kali/knowledge/ /home/kali/knowledge/
# The kernel `ctf-kb` skill describes a knowledge base and is advertised only
# where one exists. A Worker's HOME is its workspace, not /home/kali, so the
# launcher's `~` default cannot find the baked tree; name it here instead. With
# no ctf-kb stage the directory is absent and the launcher keeps the skill out.
ENV PI_KERNEL_CTF_KB=/home/kali/ctf-kb
COPY --from=knowledge /opt/muteki/knowledge-commits.tsv /opt/muteki/knowledge-commits.tsv
COPY --from=knowledge /usr/share/wordlists/ctf-micro/ /usr/share/wordlists/ctf-micro/
# The kernel agent's retrieval tool reads the baked corpus indexes: the fetched
# knowledge trees, the project's own notes, and the CTF knowledge base when one
# was supplied. The order is the order `knowledge_search` merges them: the
# curated notes come before the host's 6 GB corpus, whose top hit is often a
# same-word-different-bug match. The launcher only defaults this when the
# environment does not set it, so a run can point `knowledge_search` at another
# index without losing the corpora.
ENV PI_KERNEL_RAG_INDEXES=/home/kali/knowledge/index.sqlite:/home/kali/knowledge/project-kb.sqlite:/home/kali/knowledge/ctf-kb.sqlite
RUN set -eu; \
    if [ "$WORKER_KNOWLEDGE_INDEX" = "1" ]; then \
      test -r /home/kali/knowledge/index.sqlite && \
      chown -R kali:kali /home/kali/knowledge && \
      chmod -R a+rX /home/kali/knowledge; \
    fi; \
    if [ "$WORKER_CTF_KB" = "1" ]; then \
      test -r /home/kali/knowledge/ctf-kb.sqlite && \
      chown -R kali:kali /home/kali/ctf-kb /home/kali/knowledge && \
      chmod -R a+rX /home/kali/ctf-kb /home/kali/knowledge; \
    fi; \
    if [ "$WORKER_PROJECT_KB" = "1" ]; then \
      test -r /home/kali/knowledge/project-kb.sqlite && \
      chmod -R a+rX /opt/pi-kernel/kb /home/kali/knowledge; \
    fi
ARG CHISEL_VERSION=1.12.0
RUN mkdir -p /usr/share/chisel-common-binaries && \
    curl -fsSL --connect-timeout 15 --max-time 180 --retry 3 "https://github.com/jpillora/chisel/releases/download/v${CHISEL_VERSION}/chisel_${CHISEL_VERSION}_linux_amd64.gz" -o /tmp/chisel-amd64.gz && \
    curl -fsSL --connect-timeout 15 --max-time 180 --retry 3 "https://github.com/jpillora/chisel/releases/download/v${CHISEL_VERSION}/chisel_${CHISEL_VERSION}_linux_arm64.gz" -o /tmp/chisel-arm64.gz && \
    printf '%s\n' 'f3f180f1d93aa72cce4e6386f98cc06569a0146fbd65eb4423cf83e6434bcfe6  /tmp/chisel-amd64.gz' '2ec6152cd2c74fe0146d4d79e4e7aa174521368c56e433d55e023a92ea404ec3  /tmp/chisel-arm64.gz' > /opt/muteki/chisel-assets.sha256 && \
    sha256sum -c /opt/muteki/chisel-assets.sha256 && \
    gzip -dc /tmp/chisel-amd64.gz > /usr/share/chisel-common-binaries/chisel-linux-amd64 && \
    gzip -dc /tmp/chisel-arm64.gz > /usr/share/chisel-common-binaries/chisel-linux-arm64 && \
    chmod 0755 /usr/share/chisel-common-binaries/chisel-linux-* && \
    file /usr/share/chisel-common-binaries/chisel-linux-amd64 | grep -Eq 'x86-64.*statically linked' && \
    file /usr/share/chisel-common-binaries/chisel-linux-arm64 | grep -Eq 'ARM aarch64.*statically linked' && \
    rm /tmp/chisel-amd64.gz /tmp/chisel-arm64.gz
COPY runtime_agent-${TARGETARCH} /opt/muteki/runtime_agent
COPY browser_coord.py /opt/muteki/browser_coord.py
COPY agent-browser.SKILL.md /opt/muteki/agent-browser/SKILL.md
COPY AGENTS.curated.md /opt/muteki/AGENTS.md
COPY AGENTS.curated.md /opt/muteki/CLAUDE.md
COPY blackboard.SKILL.md /opt/muteki/muteki-blackboard/SKILL.md
COPY blackboard.py /opt/muteki/muteki-blackboard/blackboard.py
RUN test -x /usr/lib/chromium/chromium-headless-shell && \
    ln -sfn /usr/lib/chromium/chromium-headless-shell /usr/bin/chromium && \
    python3 -m pip install --break-system-packages --no-cache-dir pycryptodome==3.23.0 && \
    TERM=xterm python3 -c "import pwn, z3, sympy, gmpy2, Crypto" && \
    chmod 0755 /opt/muteki/runtime_agent /opt/muteki/browser_coord.py /opt/muteki/muteki-blackboard/blackboard.py && \
    cp /opt/muteki/muteki-blackboard/blackboard.py /usr/local/bin/blackboard.py && \
    python3 /opt/muteki/capabilities.py
LABEL org.opencontainers.image.title="muteki-worker" \
      org.opencontainers.image.description="Curated Kali Worker with scoped Runner and pinned agent CLIs" \
      io.muteki.capabilities.schema="1" \
      io.muteki.image.flavor="curated"
USER root
WORKDIR /home/kali/workspace
ENTRYPOINT ["/opt/muteki/runtime_agent", "--sock", "/run/muteki/control/control.sock", "--workspace", "/home/kali/workspace"]
