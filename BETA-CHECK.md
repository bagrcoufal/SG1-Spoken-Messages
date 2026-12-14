# Spoken Messages beta checklist

1. On a paired gate, run the updated installer over the existing installation. Use the same HTTPS address if the gate is configured for a different community endpoint. The installer reports when it preserves a locally edited bridge program or service unit.

   ```sh
   sudo python3 install.py --target /home/pi/sg1_v4 --community-bridge
   ```

2. Reboot the Pi. Before manually starting or restarting any services, run the check with the actual receiver unit, the local composer's recipients URL, and this gate's community relay ID. Replace the placeholder URL and ID below. On Highlander the local Retro API path is `/spoken-send/api/recipients`. Pass `--origin` if the origin expected by the local composer differs from the endpoint's origin.

   ```sh
   python3 tests/check_beta.py \
     --receiver sg1-spoken-messages.service \
     --recipients-url LOCAL_RECIPIENTS_URL \
     --gate-id YOUR_RELAY_GATE_ID
   ```

   Keep the gate idle during the check. The script verifies service startup and then checks that the gate stays available for English messages for 24 seconds. Add `--peer-id PEER_RELAY_GATE_ID` to check a second idle gate during the same interval.

3. Exchange a short message with the other gate. At each end, confirm the caller name, alarm, and complete spoken playback.
