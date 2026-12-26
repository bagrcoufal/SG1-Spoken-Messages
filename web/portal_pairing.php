<?php
declare(strict_types=1);

function pairingData(string $directory): array
{
    $file = $directory . '/pairing.json';
    return is_file($file)
        ? json_decode(file_get_contents($file), true, 512, JSON_THROW_ON_ERROR)
        : ['invites' => [], 'gates' => []];
}

function updatePairing(string $directory, callable $update): array
{
    $lock = fopen($directory . '/pairing.lock', 'c');
    if ($lock === false || !flock($lock, LOCK_EX)) {
        throw new RuntimeException('Cannot lock pairing state');
    }
    try {
        $state = pairingData($directory);
        $original = $state;
        $result = $update($state, time());
        if ($state === $original) {
            return $result;
        }
        $temp = $directory . '/pairing.tmp';
        if (file_put_contents($temp, json_encode($state, JSON_THROW_ON_ERROR)) === false ||
            !rename($temp, $directory . '/pairing.json')) {
            throw new RuntimeException('Cannot commit pairing state');
        }
        return $result;
    } finally {
        fclose($lock);
    }
}

function validGlyphs($value): bool
{
    if (!is_array($value) || count($value) !== 6 || array_values($value) !== $value) {
        return false;
    }
    foreach ($value as $symbol) {
        if (!is_int($symbol) || $symbol < 1 || $symbol > 39) {
            return false;
        }
    }
    return count(array_unique($value)) === 6;
}

function validPairingName($name): bool
{
    return is_string($name) && preg_match('/\A[^\p{C}<>]{1,120}\z/u', trim($name)) === 1;
}

function relayEnrollment(string $directory, array $config, array $manual, string $action, array $body): void
{
    $worker = $action !== 'enrollment-submit';
    $token = $_SERVER['HTTP_X_SG1_ENROLLMENT_KEY'] ?? '';
    if ($worker && !hash_equals($config['bridge_hash'], hash('sha256', $_SERVER['HTTP_X_STARGATE_KEY'] ?? ''))) {
        jsonReply(401, ['error' => 'unauthorized']);
    }
    if (!$worker && !validHash($token)) {
        jsonReply(400, ['error' => 'invalid_request']);
    }
    $network = hash('sha256', $_SERVER['REMOTE_ADDR'] ?? '');
    [$status, $value] = updatePairing($directory, static function (array &$state, int $now) use ($action, $body, $manual, $token, $network): array {
        $state['enrollment'] ??= [];
        foreach ($state['enrollment'] as $id => $entry) {
            if ($entry['until'] <= $now) {
                unset($state['enrollment'][$id]);
            }
        }
        if ($action === 'enrollment-list') {
            $pending = array_filter($state['enrollment'], static fn($entry) => !isset($entry['grant']));
            return [200, ['pending' => (object) array_slice($pending, 0, 4, true)]];
        }
        $address = $body['address'] ?? null;
        $public = $body['public_key'] ?? null;
        if (!validGlyphs($address) || !validHash($public)) {
            return [400, ['error' => 'invalid_gate']];
        }
        $id = $action === 'enrollment-submit' ? hash('sha256', $token) : ($body['request_id'] ?? null);
        if (!validHash($id)) {
            return [400, ['error' => 'invalid_request']];
        }
        $entry = $state['enrollment'][$id] ?? null;
        if ($entry && ($entry['address'] !== $address || !hash_equals($entry['public_key'], $public))) {
            return [409, ['error' => 'enrollment_request_conflict']];
        }
        foreach ($manual + $state['gates'] as $gate => $paired) {
            if (($paired['address'] ?? null) !== $address && ($paired['bridge_hash'] ?? null) !== $id) {
                continue;
            }
            if (isset($state['gates'][$gate]) && ($paired['enabled'] ?? false) === true &&
                $paired['address'] === $address && hash_equals($paired['bridge_hash'], $id)) {
                return [200, ['gate' => $gate]];
            }
            return [409, ['error' => 'subspace_gate_already_registered']];
        }
        if ($action === 'enrollment-submit') {
            if ($entry) {
                return [200, $entry['grant'] ?? ['status' => 'pending']];
            }
            $sameNetwork = array_filter($state['enrollment'], static fn($item) => ($item['network'] ?? '') === $network);
            $sameAddress = array_filter($state['enrollment'], static fn($item) => $item['address'] === $address);
            if (count($state['enrollment']) >= 32 || count($sameNetwork) >= 4 || count($sameAddress) >= 2) {
                return [429, ['error' => 'enrollment_queue_full']];
            }
            $state['enrollment'][$id] = ['address' => $address, 'public_key' => $public, 'network' => $network, 'until' => $now + 180];
            return [200, ['status' => 'pending']];
        }
        $name = $body['name'] ?? null;
        if (!$entry || !validPairingName($name)) {
            return [404, ['error' => 'enrollment_request_missing']];
        }
        if (isset($entry['grant'])) {
            return [200, ['status' => 'approved']];
        }
        foreach ($state['invites'] as $key => $invite) {
            if ($invite['until'] <= $now) {
                unset($state['invites'][$key]);
            }
        }
        if (count($state['invites']) >= 64) {
            return [503, ['error' => 'too_many_active_invites']];
        }
        $name = trim($name);
        $code = bin2hex(random_bytes(32));
        $until = $now + 180;
        $state['invites'][hash('sha256', $code)] = ['address' => $address, 'name' => $name, 'bridge_hash' => $id, 'until' => $until];
        $state['enrollment'][$id]['grant'] = ['invite' => $code, 'address' => $address, 'name' => $name];
        $state['enrollment'][$id]['until'] = $until;
        return [200, ['status' => 'approved']];
    });
    jsonReply($status, $value);
}

function handlePairing(string $directory, array $config, array $manual, $action): void
{
    if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
        header('Allow: POST');
        jsonReply(405, ['error' => 'method']);
    }
    if (!validHash($config['pairing_admin_hash'] ?? null)) {
        jsonReply(503, ['error' => 'pairing_unavailable']);
    }
    $body = json_decode(file_get_contents('php://input', false, null, 0, 2048), true);
    if (!is_array($body)) {
        jsonReply(400, ['error' => 'invalid_request']);
    }
    if (in_array($action, ['invite', 'revoke'], true)) {
        $requestKey = hash('sha256', $_SERVER['HTTP_X_STARGATE_PAIRING_ADMIN'] ?? '');
        if (!hash_equals($config['pairing_admin_hash'], $requestKey)) {
            jsonReply(401, ['error' => 'unauthorized']);
        }
    }
    try {
        if (in_array($action, ['enrollment-submit', 'enrollment-list', 'enrollment-approve'], true)) {
            relayEnrollment($directory, $config, $manual, $action, $body);
        }
        if ($action === 'subspace-invite') {
            $requestKey = hash('sha256', $_SERVER['HTTP_X_STARGATE_KEY'] ?? '');
            if (!hash_equals($config['bridge_hash'], $requestKey)) {
                jsonReply(401, ['error' => 'unauthorized']);
            }
            $address = $body['address'] ?? null;
            $name = $body['name'] ?? null;
            $bridge = $body['bridge_hash'] ?? null;
            if (!validGlyphs($address) || !validHash($bridge) || !validPairingName($name)) {
                jsonReply(400, ['error' => 'invalid_gate']);
            }
            $name = trim($name);
            $code = hash_hmac('sha256', json_encode([$address, $name, $bridge], JSON_THROW_ON_ERROR),
                              $config['bridge_hash']);
            [$status, $value] = updatePairing($directory, static function (array &$state, int $now) use ($address, $name, $bridge, $code, $manual): array {
                $knownGate = null;
                foreach ($manual + $state['gates'] as $gate => $entry) {
                    if (($entry['address'] ?? null) === $address || ($entry['name'] ?? null) === $name ||
                        ($entry['bridge_hash'] ?? null) === $bridge) {
                        if (isset($state['gates'][$gate]) && ($entry['enabled'] ?? false) === true &&
                            ($entry['address'] ?? null) === $address && ($entry['name'] ?? null) === $name &&
                            ($entry['bridge_hash'] ?? null) === $bridge) {
                            $knownGate = $gate;
                            continue;
                        }
                        return [409, ['error' => 'gate_already_registered']];
                    }
                }
                foreach ($state['invites'] as $id => $invite) {
                    if ($invite['until'] <= $now) {
                        unset($state['invites'][$id]);
                    }
                }
                $id = hash('sha256', $code);
                if (!isset($state['invites'][$id]) && count($state['invites']) >= 64) {
                    return [503, ['error' => 'too_many_active_invites']];
                }
                $grant = ['address' => $address, 'name' => $name, 'bridge_hash' => $bridge, 'until' => $now + 600];
                if ($knownGate !== null) {
                    $grant['used'] = $knownGate;
                }
                $state['invites'][$id] = $grant;
                return [200, ['invite' => $code, 'expires_in' => 600]];
            });
            jsonReply($status, $value);
        }
        if ($action === 'invite') {
            $address = $body['address'] ?? null;
            if (!validGlyphs($address)) {
                jsonReply(400, ['error' => 'six_distinct_glyphs_required']);
            }
            [$status, $value] = updatePairing($directory, static function (array &$state, int $now) use ($address): array {
                foreach ($state['invites'] as $id => $invite) {
                    if ($invite['until'] <= $now) {
                        unset($state['invites'][$id]);
                    }
                }
                if (count($state['invites']) >= 64) {
                    return [409, ['error' => 'too_many_active_invites']];
                }
                $code = bin2hex(random_bytes(32));
                $state['invites'][hash('sha256', $code)] = ['address' => $address, 'until' => $now + 86400];
                return [200, ['invite' => $code, 'expires_in' => 86400]];
            });
            jsonReply($status, $value);
        }
        if ($action === 'redeem') {
            $invite = $body['invite'] ?? null;
            $bridge = $body['bridge_hash'] ?? null;
            $address = $body['address'] ?? null;
            $name = $body['name'] ?? null;
            if (!validHash($invite) || !validHash($bridge) || !validGlyphs($address) ||
                !validPairingName($name)) {
                jsonReply(400, ['error' => 'invalid_gate']);
            }
            $name = trim($name);
            [$status, $value] = updatePairing($directory, static function (array &$state, int $now) use ($invite, $bridge, $address, $name, $manual): array {
                $id = hash('sha256', $invite);
                $grant = $state['invites'][$id] ?? [];
                if (($grant['until'] ?? 0) <= $now || ($grant['address'] ?? []) !== $address ||
                    (isset($grant['bridge_hash']) && ($grant['bridge_hash'] !== $bridge || $grant['name'] !== $name))) {
                    return [403, ['error' => 'invite_invalid_expired_or_wrong_address']];
                }
                if (isset($grant['used'])) {
                    $existing = $state['gates'][$grant['used']] ?? [];
                    if (($existing['enabled'] ?? false) === true &&
                        ($existing['name'] ?? null) === $name && ($existing['bridge_hash'] ?? null) === $bridge) {
                        return [200, ['gate' => $grant['used']]];
                    }
                    return [403, ['error' => 'invite_already_used']];
                }
                foreach ($manual + $state['gates'] as $entry) {
                    if (($entry['bridge_hash'] ?? null) === $bridge || ($entry['name'] ?? null) === $name ||
                        ($entry['address'] ?? null) === $address) {
                        return [409, ['error' => 'gate_already_registered']];
                    }
                }
                $gate = 'fan-' . bin2hex(random_bytes(8));
                $state['gates'][$gate] = [
                    'name' => $name, 'address' => $address, 'bridge_hash' => $bridge,
                    'enabled' => true, 'send' => true, 'relay' => true,
                ];
                $state['invites'][$id]['used'] = $gate;
                return [200, ['gate' => $gate]];
            });
            jsonReply($status, $value);
        }
        if ($action === 'revoke') {
            [$status, $value] = updatePairing($directory, static function (array &$state) use ($body): array {
                $id = $body['gate'] ?? '';
                if (!is_string($id) || !isset($state['gates'][$id])) {
                    return [404, ['error' => 'gate_not_found']];
                }
                $state['gates'][$id]['enabled'] = false;
                return [200, ['revoked' => true]];
            });
            jsonReply($status, $value);
        }
        jsonReply(404, ['error' => 'not_found']);
    } catch (Throwable $exception) {
        jsonReply(503, ['error' => 'pairing_unavailable']);
    }
}
