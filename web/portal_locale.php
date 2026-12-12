<?php
declare(strict_types=1);

function browserLanguage(string $accept): string
{
    $language = 'en';
    $best = 0.0;
    foreach (explode(',', $accept) as $entry) {
        if (!preg_match('/^\s*(cs|en)(?:-[a-z0-9-]+)?(?:\s*;\s*q=(0(?:\.\d+)?|1(?:\.0+)?))?\s*$/i', $entry, $matches)) {
            continue;
        }
        $weight = isset($matches[2]) ? (float) $matches[2] : 1.0;
        if ($weight > $best) {
            $best = $weight;
            $language = strtolower($matches[1]);
        }
    }
    return $language;
}

function tr(string $key): string
{
    global $language;
    static $strings = [
        'unavailable' => ['Message reception is temporarily unavailable.', 'Příjem zpráv je dočasně nedostupný.'],
        'login_unavailable' => ['Gate sign-in is temporarily unavailable.', 'Přihlášení z brány je dočasně nedostupné.'],
        'login_expired' => ['Gate sign-in expired. Open the form again from the gate configuration.', 'Přihlášení z brány vypršelo. Otevři formulář znovu z nastavení brány.'],
        'form_expired' => ['The form expired. Reload the page and try again.', 'Formulář vypršel. Obnov stránku a zkus to znovu.'],
        'wrong_code' => ['The access code is incorrect.', 'Přístupový kód nesouhlasí.'],
        'disabled' => ['This gate is not receiving messages. Choose another gate.', 'Vybraná brána nepřijímá zprávy. Vyber jinou bránu.'],
        'invalid_text' => ['Enter one line of text, up to 300 characters.', 'Zadej zprávu na jeden řádek, nejvýše 300 znaků.'],
        'unsupported_language' => ['This gate cannot read the selected language.', 'Vybraná brána neumí tento jazyk přečíst.'],
        'invalid_language' => ['Choose the language in which the gate should read the message.', 'Vyber jazyk, ve kterém má brána zprávu přečíst.'],
        'disconnected' => ['The selected gate disconnected. Choose another or try again later.', 'Vybraná brána se odpojila. Vyber jinou nebo to zkus později.'],
        'queue_full' => ['The queue is full. Try again shortly.', 'Fronta je plná. Zkus to za chvíli.'],
        'queue_unavailable' => ['The queue is temporarily unavailable.', 'Fronta je dočasně nedostupná.'],
        'list_unavailable' => ['The gate list is temporarily unavailable.', 'Seznam bran je dočasně nedostupný.'],
        'status_unavailable' => ['Message status is temporarily unavailable.', 'Stav zprávy je dočasně nedostupný.'],
        'queued' => ['Waiting for the gate.', 'Čeká na bránu.'],
        'ready' => ['Waiting for the destination gate to collect the message.', 'Čeká na vyzvednutí cílovou bránou.'],
        'sending' => ['The gate is dialing.', 'Brána se vytáčí.'],
        'accepted' => ['The gate accepted the text for playback.', 'Brána přijala text k přečtení.'],
        'failed' => ['Delivery could not be confirmed.', 'Odeslání se nepodařilo potvrdit.'],
        'expired' => ['The message expired before delivery.', 'Čas na vyzvednutí zprávy vypršel.'],
        'title' => ['Stargate message', 'Zpráva na hvězdnou bránu'],
        'back' => ['← Back to settings', '← Zpět na nastavení'],
        'heading' => ['Send a message to a gate', 'Poslat zprávu na bránu'],
        'identity' => ['Signed in from %s.', 'Přihlášeno z brány %s.'],
        'nothing' => ['No gates are accepting messages right now.', 'Žádná brána právě nepřijímá zprávy.'],
        'reload' => ['Refresh gate list', 'Obnovit seznam'],
        'target' => ['Destination gate', 'Cílová brána'],
        'busy' => ['Busy', 'Obsazena'],
        'message' => ['Message text', 'Text zprávy'],
        'spoken_language' => ['Spoken language', 'Jazyk čtení'],
        'max_length' => ['Up to 300 characters.', 'Až 300 znaků.'],
        'send' => ['Dial and send', 'Vytočit a odeslat'],
        'refresh_status' => ['Refresh status', 'Obnovit stav'],
        'logout' => ['Sign out', 'Odhlásit se'],
        'password' => ['Access code', 'Přístupový kód'],
        'login' => ['Sign in', 'Přihlásit se'],
        'language' => ['Interface language', 'Jazyk rozhraní'],
    ];
    return $strings[$key][$language === 'cs' ? 1 : 0];
}
