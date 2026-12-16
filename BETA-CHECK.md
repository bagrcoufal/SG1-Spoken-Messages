# Spoken Messages beta checklist

1. On a physical gate running stock SG1 v4.0.0a23, run the full installer. For an existing paired installation, use the same HTTPS address if the gate is configured for a different community endpoint. The installer reports when it preserves a locally edited bridge program or service unit. If the full installer stops on conflicting DHD changes, record the error and keep the existing integration.

   ```sh
   sudo python3 install.py --target /home/pi/sg1_v4 --community-bridge
   ```

   On a first installation, load the add-on in the SG1 service, enable **Spoken Messages Enabled** in **Admin → Configuration → Spoken Messages**, save the setting, and verify that the gate pairs with the community relay.

2. Reboot the Pi. Before manually starting or restarting any services, run the check with the actual receiver unit, the local composer's recipients URL, and this gate's community relay ID. Replace the placeholder URL and ID below. On Highlander the local Retro API path is `/spoken-send/api/recipients`. Pass `--origin` if the origin expected by the local composer differs from the endpoint's origin.

   ```sh
   python3 tests/check_beta.py \
     --receiver sg1-spoken-messages.service \
     --recipients-url LOCAL_RECIPIENTS_URL \
     --gate-id YOUR_RELAY_GATE_ID
   ```

   Keep the gate idle during the check. The script verifies service startup and then checks that the gate stays available for English messages for 24 seconds. Add `--peer-id PEER_RELAY_GATE_ID` to check a second idle gate during the same interval.

3. Exchange a short message with the other gate. At each end, confirm the caller name, alarm, and complete spoken playback.


4. Check optional conversation history. Leave it off for the first message and confirm that full inbox playback deletes the local copy. Enable **Keep local conversation history**, send a message from **Compose locally**, and get a reply. In **Conversations**, check that both directions show in one thread, the sent text matches the submitted translation, and the reply remains after playback. Check the DHD indicator, restart the Pi, and confirm the history is still there.
