<?php
declare(strict_types=1);

require __DIR__ . '/portal_locale.php';
require __DIR__ . '/portal_pairing.php';
$language = browserLanguage($_SERVER['HTTP_ACCEPT_LANGUAGE'] ?? '');


header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');
header("Content-Security-Policy: default-src 'none'; style-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");
header('Referrer-Policy: no-referrer');

const HOME_GATE = 'home';
const PRESENCE_SECONDS = 18;
const LEASE_SECONDS = 12;
const LOGIN_TICKET_SECONDS = 45;
const QUEUE_LIMIT = 4;
const WAIT_SECONDS = 180;
const SEND_SECONDS = 160;
const KEEP_SECONDS = 600;
const SPOKEN_LANGUAGES = ['en' => 'English', 'cs' => 'Čeština', 'sk' => 'Slovenčina',
                          'de' => 'Deutsch', 'fr' => 'Français', 'pl' => 'Polski',
                          'nl' => 'Nederlands', 'sv' => 'Svenska'];

$dataDir = getenv('STARGATE_MESSAGE_DATA') ?: dirname(__DIR__, 4) . '/stargate-message-data';
$config = json_decode(@file_get_contents($dataDir . '/config.json') ?: '', true);
function gateSettingsOrigin($value): ?string
{
    if (!is_string($value) || strlen($value) > 255 || !filter_var($value, FILTER_VALIDATE_URL)) {
        return null;
    }
    $parts = parse_url($value);
    if (!is_array($parts) || !in_array($parts['scheme'] ?? '', ['http', 'https'], true) ||
        !isset($parts['host']) || array_intersect(['user', 'pass', 'path', 'query', 'fragment'], array_keys($parts))) {
        return null;
    }
    return $value;
}

function validHash($hash): bool
{
    return is_string($hash) && preg_match('/\A[a-f0-9]{64}\z/', $hash) === 1;
}

if (!is_array($config) || !validHash($config['sender_hash'] ?? null) ||
    !validHash($config['bridge_hash'] ?? null)) {
    http_response_code(503);
    exit(tr('unavailable'));
}

// Existing deployments retain their token and their original destination.
$gates = [
    HOME_GATE => [
        'name' => $config['home_name'] ?? 'Home Stargate', 'address' => $config['home_address'] ?? null, 'bridge_hash' => $config['bridge_hash'],
        'relay' => $config['home_relay'] ?? true, 'send' => $config['home_send'] ?? false, 'priority' => 1,
    ],
];
$gateHashes = [$config['bridge_hash'] => HOME_GATE];
$senderHashes = [];
if ($gates[HOME_GATE]['send'] === true && validHash($config['home_sender_hash'] ?? null)) {
    $senderHashes[$config['home_sender_hash']] = HOME_GATE;
}
$manual = (array) ($config['gates'] ?? []);
try {
    $registered = $manual + (pairingData($dataDir)['gates'] ?? []);
} catch (Throwable $exception) {
    $registered = $manual;
}
foreach ($registered as $id => $gate) {
    if (!is_string($id) || !preg_match('/\A[a-z][a-z0-9-]{0,62}\z/', $id) ||
        isset($gates[$id]) || !is_array($gate) || ($gate['enabled'] ?? false) !== true ||
        !is_string($gate['name'] ?? null) || trim($gate['name']) === '' ||
        !validHash($gate['bridge_hash'] ?? null) || isset($gateHashes[$gate['bridge_hash']])) {
        continue;
    }
    $gates[$id] = $gate;
    $gateHashes[$gate['bridge_hash']] = $id;
    if (($gate['send'] ?? false) === true && validHash($gate['sender_hash'] ?? null) &&
        !isset($senderHashes[$gate['sender_hash']])) {
        $senderHashes[$gate['sender_hash']] = $id;
    }
}
// An API credential or shared anonymous code cannot double as a gate sender code.
foreach ($gateHashes as $hash => $id) {
    unset($senderHashes[$hash]);
}
unset($senderHashes[$config['sender_hash']]);


function usingQueue(string $directory, callable $action)
{
    $lock = fopen($directory . '/queue.lock', 'c');
    if ($lock === false || !flock($lock, LOCK_EX)) {
        throw new RuntimeException('Cannot lock queue');
    }
    try {
        $path = $directory . '/queue.json';
        $saved = file_exists($path) ? json_decode(file_get_contents($path), true, 512, JSON_THROW_ON_ERROR) : [];
        if (!is_array($saved)) {
            throw new RuntimeException('Invalid queue');
        }
        $entries = $saved['messages'] ?? $saved;
        $routing = $saved['routing'] ?? ['presence' => [], 'leader' => null, 'until' => 0];
        $now = time();
        foreach ($routing['tickets'] ?? [] as $hash => $ticket) {
            if ($ticket['until'] <= $now) {
                unset($routing['tickets'][$hash]);
            }
        }
        foreach ($entries as $id => &$entry) {
            if (!isset($entry['gate']) || $entry['gate'] === 'ankh-nefer') {
                $entry['gate'] = HOME_GATE;
            }
            if ($entry['created'] + KEEP_SECONDS <= $now) {
                unset($entries[$id]);
            } elseif (in_array($entry['state'], ['queued', 'ready'], true) && $entry['created'] + WAIT_SECONDS <= $now) {
                $entry['state'] = 'expired';
                unset($entry['text']);
            } elseif ($entry['state'] === 'sending' && $entry['started'] + SEND_SECONDS <= $now) {
                $entry['state'] = 'failed';
                unset($entry['started']);
            }
        }
        unset($entry);
        $result = $action($entries, $now, $routing);
        $new = ['messages' => $entries, 'routing' => $routing];
        if ($new !== $saved) {
            $temporary = $directory . '/queue.tmp';
            if (file_put_contents($temporary, json_encode($new, JSON_THROW_ON_ERROR)) === false ||
                !rename($temporary, $path)) {
                throw new RuntimeException('Cannot save queue');
            }
        }
        return $result;
    } finally {
        fclose($lock);
    }
}

function jsonReply(int $status, array $response): void
{
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($response, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE);
    exit;
}

function parseMessage($text): ?string
{
    if (!is_string($text) || strlen($text) > 1600) {
        return null;
    }
    $text = trim($text);
    if ($text === '' || !preg_match('/\A[^\x{0000}-\x{001F}\x{007F}]{1,300}\z/u', $text)) {
        return null;
    }
    return $text;
}

function available(array $presence, int $now, int $seconds = PRESENCE_SECONDS): bool
{
    return in_array($presence['state'] ?? '', ['idle', 'busy'], true) &&
        ($presence['seen'] ?? 0) + $seconds > $now;
}

function receivingLanguages(array $presence): array
{
    return $presence['languages'] ?? ['en', 'cs'];
}

function dispatch(array &$entries, array &$routing, array $gates, string $gateId, string $state, int $now,
                  ?array $languages = null): array
{
    $routing['presence'][$gateId] = ['state' => $state, 'seen' => $now];
    if ($languages !== null) {
        $routing['presence'][$gateId]['languages'] = $languages;
    }
    foreach ($routing['presence'] as $id => $presence) {
        if (!isset($gates[$id]) || $presence['seen'] + KEEP_SECONDS <= $now) {
            unset($routing['presence'][$id]);
        }
    }

    $leader = $routing['leader'];
    if ($leader === null || !isset($gates[$leader]) ||
        ($gates[$leader]['relay'] ?? true) !== true || $routing['until'] <= $now ||
        !available($routing['presence'][$leader] ?? [], $now, LEASE_SECONDS)) {
        $candidates = array_filter($gates, static function (array $gate, string $id) use ($routing, $now): bool {
            return ($gate['relay'] ?? true) === true &&
                available($routing['presence'][$id] ?? [], $now, LEASE_SECONDS);
        }, ARRAY_FILTER_USE_BOTH);
        uksort($candidates, static function (string $left, string $right) use ($gates): int {
            return [($gates[$left]['priority'] ?? 1000), $left] <=> [($gates[$right]['priority'] ?? 1000), $right];
        });
        $leader = array_key_first($candidates);
        $routing['leader'] = $leader;
        $routing['until'] = $leader === null ? 0 : $now + LEASE_SECONDS;
    }

    $released = 0;
    if ($leader === $gateId) {
        $routing['until'] = $now + LEASE_SECONDS;
        foreach ($entries as &$entry) {
            if ($entry['state'] === 'queued' &&
                available($routing['presence'][$entry['gate']] ?? [], $now)) {
                $entry['state'] = 'ready';
                $released++;
            }
        }
        unset($entry);
    }
    return ['relaying' => $leader === $gateId, 'released' => $released];
}

if (isset($_GET['pairing'])) {
    handlePairing($dataDir, $config, [HOME_GATE => $gates[HOME_GATE]] + $manual, $_GET['pairing']);
}

if (isset($_GET['image'])) {
    require_once __DIR__ . '/image_relay.php';
    imageRelay($dataDir, $gates, $gateHashes, (string) $_GET['image']);
}

$api = $_GET['bridge'] ?? '';
if ($api !== '') {
    if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
        header('Allow: POST');
        jsonReply(405, ['error' => 'method']);
    }
    $key = $_SERVER['HTTP_X_STARGATE_KEY'] ?? '';
    $gateId = $gateHashes[hash('sha256', $key)] ?? null;
    if ($gateId === null) {
        jsonReply(401, ['error' => 'unauthorized']);
    }
    try {
        if ($api === 'launch') {
            if (($gates[$gateId]['send'] ?? false) !== true) {
                jsonReply(403, ['error' => 'sender_not_authorized']);
            }
            $ticket = usingQueue($dataDir, static function (array &$entries, int $now, array &$routing) use ($gateId): ?string {
                if (!available($routing['presence'][$gateId] ?? [], $now)) {
                    return null;
                }
                $active = array_filter($routing['tickets'] ?? [], static function (array $ticket) use ($gateId): bool {
                    return $ticket['gate'] === $gateId;
                });
                if (count($active) >= 8) {
                    return null;
                }
                $code = bin2hex(random_bytes(32));
                $routing['tickets'][hash('sha256', $code)] = ['until' => $now + LOGIN_TICKET_SECONDS, 'gate' => $gateId];
                return $code;
            });
            jsonReply($ticket === null ? 409 : 200, ['ticket' => $ticket]);
        }
        if (in_array($api, ['recipients', 'send', 'status'], true)) {
            if (($gates[$gateId]['send'] ?? false) !== true) {
                jsonReply(403, ['error' => 'sender_not_authorized']);
            }
            $raw = file_get_contents('php://input', false, null, 0, 4097);
            $body = is_string($raw) && strlen($raw) <= 4096 ? json_decode($raw, true) : null;
            if (!is_array($body)) {
                jsonReply(400, ['error' => 'invalid_request']);
            }
            $id = $body['id'] ?? null;
            if ($api !== 'recipients' && (!is_string($id) || !preg_match('/\A[a-f0-9]{32}\z/', $id))) {
                jsonReply(400, ['error' => 'invalid_message_id']);
            }
            $target = $body['recipient'] ?? null;
            $lang = $body['language'] ?? null;
            $text = parseMessage($body['text'] ?? null);
            if ($api === 'send' && (!is_string($target) || !isset($gates[$target]) ||
                                     !is_string($lang) || !isset(SPOKEN_LANGUAGES[$lang]) || $text === null)) {
                jsonReply(400, ['error' => 'invalid_message']);
            }
            [$code, $response] = usingQueue($dataDir, static function (array &$entries, int $now, array &$routing)
                use ($api, $gates, $gateId, $id, $target, $lang, $text): array {
                    if ($api === 'recipients') {
                        $recipients = [];
                        foreach ($gates as $gate => $info) {
                            $presence = $routing['presence'][$gate] ?? [];
                            if (available($presence, $now)) {
                                $recipients[] = ['id' => $gate, 'label' => $info['name'],
                                                 'busy' => $presence['state'] === 'busy',
                                                 'languages' => receivingLanguages($presence)];
                            }
                        }
                        return [200, ['recipients' => $recipients]];
                    }
                    $key = hash('sha256', $gateId . ':' . $id);
                    $entryId = substr($key, 0, 32);
                    $entry = $entries[$entryId] ?? null;
                    if ($api === 'send') {
                        $digest = hash('sha256', json_encode([$target, $lang, $text], JSON_THROW_ON_ERROR));
                        if ($entry !== null && (($entry['composer_owner'] ?? null) !== $gateId ||
                                               ($entry['composer_digest'] ?? null) !== $digest)) {
                            return [409, ['error' => 'request_id_conflict']];
                        }
                        if ($entry === null) {
                            $presence = $routing['presence'][$target] ?? [];
                            if (!available($presence, $now) || $presence['state'] !== 'idle') {
                                return [409, ['error' => 'recipient_unavailable']];
                            }
                            if (!in_array($lang, receivingLanguages($presence), true)) {
                                return [409, ['error' => 'recipient_language_unsupported']];
                            }
                            $pending = 0;
                            foreach ($entries as $existing) {
                                if ($existing['gate'] === $target &&
                                    in_array($existing['state'], ['queued', 'ready', 'sending'], true)) {
                                    ++$pending;
                                }
                            }
                            if ($pending >= QUEUE_LIMIT) {
                                return [409, ['error' => 'queue_full']];
                            }
                            $entries[$entryId] = $entry = [
                                'created' => $now, 'gate' => $target, 'state' => 'queued',
                                'text' => $text, 'lang' => $lang,
                                'sender' => ['id' => $gateId, 'name' => $gates[$gateId]['name']],
                                'composer_owner' => $gateId, 'composer_digest' => $digest,
                            ];
                        }
                    }
                    if (($entry['composer_owner'] ?? null) !== $gateId) {
                        return [404, ['error' => 'message_not_found']];
                    }
                    return [200, ['status' => $entry['state'],
                                  'done' => in_array($entry['state'], ['accepted', 'failed', 'expired'], true)]];
                });
            jsonReply($code, $response);
        }
        if ($api === 'dispatch') {
            $body = json_decode(file_get_contents('php://input', false, null, 0, 256), true);
            $state = $body['state'] ?? '';
            if (!in_array($state, ['idle', 'busy', 'disabled', 'offline'], true)) {
                jsonReply(400, ['error' => 'invalid_state']);
            }
            $languages = null;
            if (is_array($body) && array_key_exists('languages', $body)) {
                if (!is_array($body['languages']) || !array_is_list($body['languages']) ||
                    count($body['languages']) > count(SPOKEN_LANGUAGES)) {
                    jsonReply(400, ['error' => 'invalid_languages']);
                }
                $languages = [];
                foreach ($body['languages'] as $code) {
                    if (!is_string($code) || !isset(SPOKEN_LANGUAGES[$code])) {
                        jsonReply(400, ['error' => 'invalid_languages']);
                    }
                    $languages[] = $code;
                }
                $languages = array_values(array_unique($languages));
            }
            $result = usingQueue($dataDir, static function (array &$entries, int $now, array &$routing)
                use ($gates, $gateId, $state, $languages): array {
                return dispatch($entries, $routing, $gates, $gateId, $state, $now, $languages);
            });
            jsonReply(200, $result);
        }
        if ($api === 'claim') {
            $job = usingQueue($dataDir, static function (array &$entries, int $now) use ($gateId): ?array {
                foreach ($entries as $entry) {
                    if ($entry['gate'] === $gateId && $entry['state'] === 'sending') {
                        return null;
                    }
                }
                foreach ($entries as $id => &$entry) {
                    if ($entry['gate'] === $gateId && $entry['state'] === 'ready') {
                        $text = $entry['text'];
                        $entry['state'] = 'sending';
                        $entry['started'] = $now;
                        unset($entry['text']);
                        return ['id' => $id, 'text' => $text,
                                'sender' => $entry['sender'] ?? ['id' => null, 'name' => 'Webový formulář']]
                            + (isset($entry['lang']) ? ['lang' => $entry['lang']] : []);
                    }
                }
                return null;
            });
            jsonReply(200, ['job' => $job]);
        }
        if ($api === 'finish') {
            $body = json_decode(file_get_contents('php://input', false, null, 0, 1024), true);
            $id = $body['id'] ?? null;
            $outcome = $body['outcome'] ?? null;
            if (!is_string($id) || !preg_match('/\A[a-f0-9]{32}\z/', $id) ||
                !in_array($outcome, ['accepted', 'failed'], true)) {
                jsonReply(400, ['error' => 'invalid_result']);
            }
            $updated = usingQueue($dataDir, static function (array &$entries) use ($id, $outcome, $gateId): bool {
                if (($entries[$id]['gate'] ?? null) !== $gateId) {
                    return false;
                }
                if ($entries[$id]['state'] === $outcome) {
                    return true;
                }
                if ($entries[$id]['state'] !== 'sending') {
                    return false;
                }
                $entries[$id]['state'] = $outcome;
                unset($entries[$id]['started']);
                return true;
            });
            jsonReply($updated ? 200 : 409, ['updated' => $updated]);
        }
        jsonReply(404, ['error' => 'not_found']);
    } catch (Throwable $exception) {
        jsonReply(503, ['error' => 'queue_unavailable']);
    }
}

header('Content-Type: text/html; charset=utf-8');
session_name('sg_web_message');
session_set_cookie_params([
    'lifetime' => 0, 'path' => rtrim(dirname($_SERVER['SCRIPT_NAME']), '/') . '/', 'secure' => true,
    'httponly' => true, 'samesite' => 'Lax',
]);
ini_set('session.use_strict_mode', '1');
session_start();
$requestedLanguage = $_GET['lang'] ?? $_SESSION['language'] ?? $language;
if (in_array($requestedLanguage, ['en', 'cs'], true)) {
    $language = $requestedLanguage;
}
$_SESSION['language'] = $language;
$spokenLanguage = $language;
if (($_SESSION['until'] ?? 0) < time()) {
    unset($_SESSION['until'], $_SESSION['latest'], $_SESSION['gate'], $_SESSION['issuer']);
}
if (isset($_SESSION['issuer'])) {
    $issuer = $_SESSION['issuer'];
    try {
        $allowed = ($gates[$issuer]['send'] ?? false) === true &&
            usingQueue($dataDir, static function (array &$entries, int $now, array &$routing) use ($issuer): bool {
                return available($routing['presence'][$issuer] ?? [], $now);
            });
        if (!$allowed) {
            unset($_SESSION['until'], $_SESSION['issuer'], $_SESSION['latest'], $_SESSION['gate']);
        }
    } catch (Throwable $exception) {
        unset($_SESSION['until'], $_SESSION['issuer'], $_SESSION['latest'], $_SESSION['gate']);
    }
}
$_SESSION['csrf'] = $_SESSION['csrf'] ?? bin2hex(random_bytes(24));
$error = '';
$selectedGate = $_SESSION['gate'] ?? HOME_GATE;
if (!isset($gates[$selectedGate])) {
    $selectedGate = HOME_GATE;
}
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $action = $_POST['action'] ?? '';
    $csrf = $_POST['csrf'] ?? '';
    if ($action === 'gate_login') {
        $code = $_POST['ticket'] ?? '';
        $issuer = null;
        if (is_string($code) && preg_match('/\A[a-f0-9]{64}\z/', $code)) {
            try {
                $issuer = usingQueue($dataDir, static function (array &$entries, int $now, array &$routing) use ($code, $gates): ?string {
                    $hash = hash('sha256', $code);
                    $ticket = $routing['tickets'][$hash] ?? null;
                    unset($routing['tickets'][$hash]);
                    $gate = $ticket['gate'] ?? '';
                    if (($gates[$gate]['send'] ?? false) === true &&
                        available($routing['presence'][$gate] ?? [], $now)) {
                        return $gate;
                    }
                    return null;
                });
            } catch (Throwable $exception) {
                $error = tr('login_unavailable');
            }
        }
        if ($issuer === null) {
            http_response_code(401);
            $error = $error ?: tr('login_expired');
        } else {
            session_regenerate_id(true);
            $_SESSION = ['language' => $language, 'until' => time() + 1800, 'csrf' => bin2hex(random_bytes(24)), 'issuer' => $issuer];
            $browserOrigin = gateSettingsOrigin($_SERVER['HTTP_ORIGIN'] ?? null);
            $_SESSION['settings_origin'] = $browserOrigin ?? gateSettingsOrigin($_POST['settings_origin'] ?? null);
        }
    } elseif (!is_string($csrf) || !hash_equals($_SESSION['csrf'], $csrf)) {
        http_response_code(403);
        $error = tr('form_expired');
    } elseif ($action === 'login') {
        $password = $_POST['password'] ?? '';
        $hash = is_string($password) ? hash('sha256', $password) : '';
        $issuer = $senderHashes[$hash] ?? null;
        if ($issuer !== null || hash_equals($config['sender_hash'], $hash)) {
            session_regenerate_id(true);
            $_SESSION = ['language' => $language, 'until' => time() + 1800, 'csrf' => bin2hex(random_bytes(24))];
            if ($issuer !== null) {
                $_SESSION['issuer'] = $issuer;
            }
        } else {
            http_response_code(401);
            $error = tr('wrong_code');
        }
    } elseif ($action === 'logout') {
        $_SESSION = ['language' => $language];
        session_regenerate_id(true);
    } elseif ($action === 'send' && isset($_SESSION['until'])) {
        $target = $_POST['gate'] ?? HOME_GATE;
        $text = parseMessage($_POST['text'] ?? null);
        $spokenLanguage = $_POST['spoken_language'] ?? $language;
        if (!is_string($target) || !isset($gates[$target])) {
            $error = tr('disabled');
        } elseif ($text === null) {
            $selectedGate = $target;
            $error = tr('invalid_text');
        } elseif (!is_string($spokenLanguage) || !isset(SPOKEN_LANGUAGES[$spokenLanguage])) {
            $error = tr('invalid_language');
        } else {
            $selectedGate = $target;
            $issuer = $_SESSION['issuer'] ?? null;
            $sender = ['id' => $issuer, 'name' => $gates[$issuer]['name'] ?? 'Webový formulář'];
            try {
                $_SESSION['latest'] = usingQueue($dataDir, static function (array &$entries, int $now, array &$routing) use ($text, $target, $sender, $spokenLanguage): string {
                    $presence = $routing['presence'][$target] ?? [];
                    if (!available($presence, $now)) {
                        throw new DomainException('Gate is offline');
                    }
                    if (!in_array($spokenLanguage, receivingLanguages($presence), true)) {
                        throw new InvalidArgumentException('Receiver does not support the language');
                    }
                    $pending = array_filter($entries, static function (array $entry) use ($target): bool {
                        return $entry['gate'] === $target && in_array($entry['state'], ['queued', 'ready', 'sending'], true);
                    });
                    if (count($pending) >= QUEUE_LIMIT) {
                        throw new OverflowException('Queue full');
                    }
                    $id = bin2hex(random_bytes(16));
                    $entries[$id] = ['created' => $now, 'gate' => $target, 'state' => 'queued', 'text' => $text, 'sender' => $sender, 'lang' => $spokenLanguage];
                    return $id;
                });
                $_SESSION['gate'] = $target;
            } catch (InvalidArgumentException $exception) {
                $error = tr('unsupported_language');
            } catch (DomainException $exception) {
                $error = tr('disconnected');
            } catch (OverflowException $exception) {
                $error = tr('queue_full');
            } catch (Throwable $exception) {
                $error = tr('queue_unavailable');
            }
        }
    }
    if ($error === '') {
        header('Location: ./', true, 303);
        exit;
    }
}

$targets = [];
if (isset($_SESSION['until'])) {
    try {
        $targets = usingQueue($dataDir, static function (array &$entries, int $now, array &$routing) use ($gates): array {
            $online = [];
            foreach ($gates as $id => $gate) {
                $presence = $routing['presence'][$id] ?? [];
                if (available($presence, $now)) {
                    $online[$id] = $gate + ['busy' => $presence['state'] === 'busy', 'languages' => receivingLanguages($presence)];
                }
            }
            return $online;
        });
    } catch (Throwable $exception) {
        $error = tr('list_unavailable');
    }
}
$state = '';
if (isset($_SESSION['until'], $_SESSION['latest'])) {
    try {
        $id = $_SESSION['latest'];
        $state = usingQueue($dataDir, static function (array &$entries) use ($id): string {
            return $entries[$id]['state'] ?? 'expired';
        });
    } catch (Throwable $exception) {
        $error = tr('status_unavailable');
    }
}
$labels = [
    'queued' => tr('queued'),
    'ready' => tr('ready'),
    'sending' => tr('sending'),
    'accepted' => tr('accepted'),
    'failed' => tr('failed'),
    'expired' => tr('expired'),
];
function escape(string $value): string
{
    return htmlspecialchars($value, ENT_QUOTES, 'UTF-8');
}
$csrf = escape($_SESSION['csrf'] ?? '');
$settingsOrigin = $_SESSION['settings_origin'] ??
    gateSettingsOrigin(getenv('STARGATE_SETTINGS_ORIGIN')) ?? 'http://stargate.local';
$settingsUrl = $settingsOrigin . '/config.htm';
?>
<!doctype html>
<html lang="<?= escape($language) ?>">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="stylesheet" href="messages.css">
  <title><?= escape(tr('title')) ?></title>
  <script src="spoken-language-picker.js?v=1" defer></script>
</head>
<body>
<main>
  <a href="<?= escape($settingsUrl) ?>"><?= escape(tr('back')) ?></a>
  <nav aria-label="<?= escape(tr('language')) ?>">
    <a href="?lang=en" lang="en"<?= $language === 'en' ? ' aria-current="true"' : '' ?>>English</a> ·
    <a href="?lang=cs" lang="cs"<?= $language === 'cs' ? ' aria-current="true"' : '' ?>>Čeština</a>
  </nav>
  <h1><?= escape(tr('heading')) ?></h1>
  <?php if ($error !== ''): ?><p role="alert"><?= escape($error) ?></p><?php endif ?>
  <?php if (isset($_SESSION['until'])): ?>
    <?php if (isset($_SESSION['issuer'], $gates[$_SESSION['issuer']])): ?>
      <p><?= escape(sprintf(tr('identity'), $gates[$_SESSION['issuer']]['name'])) ?></p>
    <?php endif ?>
    <?php if (!$targets): ?><p><?= escape(tr('nothing')) ?> <a href="./"><?= escape(tr('reload')) ?></a></p><?php else: ?>
    <form method="post">
      <input type="hidden" name="csrf" value="<?= $csrf ?>">
      <label for="gate"><?= escape(tr('target')) ?></label>
      <select id="gate" name="gate" required>
        <?php foreach ($targets as $id => $gate): ?>
          <option data-languages="<?= escape(implode(" ", $gate["languages"])) ?>" value="<?= escape($id) ?>"<?= $id === $selectedGate ? ' selected' : '' ?>><?= escape($gate['name']) ?><?= isset($gate['address']) ? ' · ' . escape(implode('–', $gate['address'])) : '' ?><?= $gate['busy'] ? ' · ' . escape(tr('busy')) : '' ?></option>
        <?php endforeach ?>
      </select>
      <label for="text"><?= escape(tr('message')) ?></label>
      <input id="text" name="text" type="text" maxlength="300" required aria-describedby="hint">
      <p id="hint"><?= escape(tr('max_length')) ?></p>
      <label for="spoken-language"><?= escape(tr('spoken_language')) ?></label>
      <select id="spoken-language" name="spoken_language" required>
        <?php foreach (SPOKEN_LANGUAGES as $code => $label): ?>
          <option value="<?= escape($code) ?>"<?= $spokenLanguage === $code ? ' selected' : '' ?>><?= escape($label) ?></option>
        <?php endforeach ?>
      </select>
      <button name="action" value="send"><?= escape(tr('send')) ?></button>
      <a href="./"><?= escape(tr('reload')) ?></a>
    </form>
    <?php endif ?>
    <?php if (isset($labels[$state])): ?>
      <p role="status"><strong><?= escape($gates[$_SESSION['gate'] ?? HOME_GATE]['name'] ?? tr('target')) ?></strong> · <?= escape($labels[$state]) ?>
        <?php if (in_array($state, ['queued', 'ready', 'sending'], true)): ?><a href="./"><?= escape(tr('refresh_status')) ?></a><?php endif ?>
      </p>
    <?php endif ?>
    <form method="post">
      <input type="hidden" name="csrf" value="<?= $csrf ?>">
      <button class="secondary" name="action" value="logout"><?= escape(tr('logout')) ?></button>
    </form>
  <?php else: ?>
    <form method="post">
      <input type="hidden" name="csrf" value="<?= $csrf ?>">
      <label for="password"><?= escape(tr('password')) ?></label>
      <input id="password" name="password" type="password" autocomplete="current-password" required>
      <button name="action" value="login"><?= escape(tr('login')) ?></button>
    </form>
  <?php endif ?>
</main>
</body>
</html>
