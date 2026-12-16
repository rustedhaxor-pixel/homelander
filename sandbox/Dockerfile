FROM archlinux:latest

RUN pacman -Syu --noconfirm && \
    pacman -S --noconfirm \
      sudo git python python-textual python-pytest fish htop micro inxi zip rsync curl \
      ca-certificates which tar xz && \
    pacman -Scc --noconfirm

RUN echo "%wheel ALL=(ALL:ALL) NOPASSWD: ALL" > /etc/sudoers.d/wheel && \
    chmod 440 /etc/sudoers.d/wheel && \
    useradd -m -G wheel -s /usr/bin/fish tester

USER tester
WORKDIR /home/tester
ENV SHELL=/usr/bin/fish

RUN mkdir -p /home/tester/.config/fish /home/tester/.config/zed /home/tester/.config/rclone /home/tester/.local/bin && \
    printf '[init]\n\tdefaultBranch = main\n[user]\n\tname = Sandbox Tester\n\temail = tester@example.com\n' > /home/tester/.gitconfig && \
    printf 'if status is-interactive\n    # interactive fish\nend\n' > /home/tester/.config/fish/config.fish && \
    printf '{\n  "ui_font_size": 15,\n  "theme": "One Dark"\n}\n' > /home/tester/.config/zed/settings.json && \
    printf '[myremote]\ntype = drive\ntoken = secret_test_token_do_not_commit\n' > /home/tester/.config/rclone/rclone.conf && \
    printf '#!/usr/bin/env sh\necho "zed-delta-stub"\n' > /home/tester/.local/bin/delta && \
    chmod +x /home/tester/.local/bin/delta

WORKDIR /workspace
CMD ["/usr/bin/fish"]
