#!/bin/bash
# Run inside a disposable container with the candidate hook at /work/40phplist.
set -eu
mkdir -p /etc/default /usr/lib/inithooks/firstboot.d /usr/lib/inithooks/bin /root/.profile.d /tmp/fakebin
cat > /etc/default/inithooks <<'CONF'
INITHOOKS_CONF=/tmp/inithooks.conf
INITHOOKS_PATH=/usr/lib/inithooks
CONF
cat > /tmp/fakebin/systemctl <<'SYSTEMCTL'
#!/bin/bash
[[ ! -e /tmp/fence-down ]] && { [[ $1 != is-enabled ]] || [[ ! -e /tmp/fence-disabled ]]; }
SYSTEMCTL
cat > /usr/lib/inithooks/bin/phplist.py <<'PY'
#!/bin/bash
printf '%s\n' "$*" > /tmp/invoked
PY
chmod +x /tmp/fakebin/systemctl /usr/lib/inithooks/bin/phplist.py
export PATH="/tmp/fakebin:$PATH"
touch /root/.profile.d/turnkey-init-fence /usr/lib/inithooks/firstboot.d/97turnkey-init-fence-disable
chmod +x /root/.profile.d/turnkey-init-fence /usr/lib/inithooks/firstboot.d/97turnkey-init-fence-disable
cat > /tmp/inithooks.conf <<'CONF'
export AUTO_RUN=TRUE
export APP_DOMAIN=DEFAULT
export APP_PASS=root
export APP_EMAIL=admin@example.com
CONF
bash /work/40phplist
[[ ! -e /tmp/invoked ]]
echo 'PASS QEMU-style DEFAULT without a provenance file defers'
touch /tmp/fence-down
if bash /work/40phplist; then exit 1; fi
[[ ! -e /tmp/invoked ]]
rm /tmp/fence-down
touch /tmp/fence-disabled
if bash /work/40phplist; then exit 1; fi
[[ ! -e /tmp/invoked ]]
rm /tmp/fence-disabled
chmod -x /root/.profile.d/turnkey-init-fence
if bash /work/40phplist; then exit 1; fi
chmod +x /root/.profile.d/turnkey-init-fence
echo 'PASS unavailable fence or first-login action fails closed'
_TURNKEY_INIT=1 bash /work/40phplist
[[ -e /tmp/invoked ]]
rm /tmp/invoked
echo 'PASS interactive retry invokes setup'
sed -i 's/APP_DOMAIN=DEFAULT/APP_DOMAIN=mail.qa.invalid/' /tmp/inithooks.conf
bash /work/40phplist
[[ -e /tmp/invoked ]]
echo 'PASS supplied address runs unattended'
