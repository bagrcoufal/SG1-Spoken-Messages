<?php
declare(strict_types=1);

/** Opt-in binary messages. Existing text dispatch and pairing stay independent. */
const IMAGE_LIMIT = 102400;
const IMAGE_TOTAL_LIMIT = 10485760;

function imageRelay(string $dataDir, array $gates, array $gateHashes, string $action): void
{
    if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
        jsonReply(405, ['error' => 'method']);
    }
    $gate = $gateHashes[hash('sha256', $_SERVER['HTTP_X_STARGATE_KEY'] ?? '')] ?? null;
    if ($gate === null) {
        jsonReply(401, ['error' => 'unauthorized']);
    }
    if (in_array($action, ['recipients','send','status'], true) && ($gates[$gate]['send'] ?? false) !== true) {
        jsonReply(403, ['error' => 'sender_not_authorized']);
    }
    $binary = $action === 'send';
    $raw = file_get_contents('php://input', false, null, 0, ($binary ? IMAGE_LIMIT : 2048) + 1);
    if (!is_string($raw) || strlen($raw) > ($binary ? IMAGE_LIMIT : 2048)) {
        jsonReply(400, ['error' => 'invalid_size']);
    }
    $body = $binary ? [] : json_decode($raw, true);
    if (!is_array($body)) {
        jsonReply(400, ['error' => 'invalid_request']);
    }
    $id = $binary ? ($_SERVER['HTTP_X_IMAGE_ID'] ?? '') : ($body['id'] ?? '');
    if (in_array($action, ['send','status','download','finish'], true) &&
        (!is_string($id) || !preg_match('/\A[a-f0-9]{32}\z/', $id))) {
        jsonReply(400, ['error'=>'invalid_message_id']);
    }
    $target = $_SERVER['HTTP_X_IMAGE_RECIPIENT'] ?? '';
    if ($binary) {
        if (($_SERVER['CONTENT_TYPE'] ?? '') !== 'image/webp' ||
            strlen($raw) < 12 || substr($raw,0,4) !== 'RIFF' || substr($raw,8,4) !== 'WEBP') {
            jsonReply(400, ['error'=>'invalid_image']);
        }
        $info = @getimagesizefromstring($raw);
        if (!is_array($info) || $info[0] < 1 || $info[0] > 480 || $info[1] < 1 || $info[1] > 480 ||
            ($info['mime'] ?? '') !== 'image/webp') {
            jsonReply(400, ['error'=>'invalid_image']);
        }
    }

    $dir = $dataDir . '/images';
    try {
        if (!is_dir($dir) && !mkdir($dir, 0700) && !is_dir($dir)) {
            throw new RuntimeException('Cannot initialize image relay');
        }
        $lock = fopen($dir . '/queue.lock', 'c');
        if (!$lock || !flock($lock, LOCK_EX)) {
            throw new RuntimeException('Cannot lock image relay');
        }
        try {
            $path = $dir . '/queue.json';
            $state = is_file($path) ? json_decode(file_get_contents($path), true, 512, JSON_THROW_ON_ERROR)
                                    : ['presence'=>[], 'jobs'=>[]];
            $now = time();
            $jobs = &$state['jobs'];
            $presence = &$state['presence'];
            foreach ($presence as $peer => $status) {
                if (($status['seen'] ?? 0) + 18 < $now || !isset($gates[$peer])) unset($presence[$peer]);
            }
            foreach ($jobs as $key => &$job) {
                if ($job['created'] + 600 <= $now) {
                    @unlink("$dir/$key.webp");
                    unset($jobs[$key]);
                } elseif (($job['state'] === 'queued' && $job['created'] + 180 <= $now) ||
                          ($job['state'] === 'sending' && ($job['started'] ?? 0) + 160 <= $now)) {
                    $job['state'] = 'expired';
                    @unlink("$dir/$key.webp");
                }
            }
            unset($job);
            $status = 200;
            $result = [];
            $download = null;
            // Composite identifier avoids collisions between different senders.
            $key = $action === 'send' || $action === 'status' ? substr(hash('sha256',$gate.':'.$id),0,32) : $id;
            if ($action === 'presence') {
                $value = $body['state'] ?? '';
                if (!in_array($value,['idle','busy','disabled','offline'],true)) {
                    $status=400; $result=['error'=>'invalid_state'];
                } else {
                    $presence[$gate]=['state'=>$value,'seen'=>$now];
                    $result=['ok'=>true];
                }
            } elseif ($action === 'recipients') {
                $recipients=[];
                foreach ($presence as $peer=>$entry) {
                    if (in_array($entry['state'],['idle','busy'],true)) {
                        $recipients[]=['id'=>$peer,'label'=>$gates[$peer]['name'],'busy'=>$entry['state']!=='idle'];
                    }
                }
                $result=['recipients'=>$recipients];
            } elseif ($action === 'send') {
                $digest=hash('sha256',$raw);
                if (isset($jobs[$key])) {
                    $job=$jobs[$key];
                    if ($job['target']!==$target || $job['sha256']!==$digest) {
                        $status=409; $result=['error'=>'request_id_conflict'];
                    } else $result=['status'=>$job['state'],'done'=>!in_array($job['state'],['queued','sending'],true)];
                } elseif (($presence[$target]['state'] ?? '')!=='idle') {
                    $status=409; $result=['error'=>'recipient_unavailable'];
                } else {
                    $total=0; $pending=0;
                    foreach ($jobs as $job) {
                        if (in_array($job['state'],['queued','sending'],true)) {
                            $total+=$job['size'];
                            if ($job['target']===$target) ++$pending;
                        }
                    }
                    if ($pending>=4 || $total+strlen($raw)>IMAGE_TOTAL_LIMIT) {
                        $status=409; $result=['error'=>'queue_full'];
                    } else {
                        if (file_put_contents("$dir/$key.tmp",$raw)!==strlen($raw) || !rename("$dir/$key.tmp","$dir/$key.webp")) {
                            throw new RuntimeException('Cannot save image');
                        }
                        $jobs[$key]=['sender'=>$gate,'target'=>$target,'size'=>strlen($raw),'sha256'=>$digest,
                                     'created'=>$now,'state'=>'queued'];
                        $result=['status'=>'queued','done'=>false];
                    }
                }
            } elseif ($action === 'status') {
                $job=$jobs[$key]??null;
                if (!$job || $job['sender']!==$gate) {$status=404;$result=['error'=>'missing'];}
                else $result=['status'=>$job['state'],'done'=>!in_array($job['state'],['queued','sending'],true)];
            } elseif ($action === 'claim') {
                $result=['job'=>null];
                if (($presence[$gate]['state']??'')==='idle') {
                    $alreadySending=false;
                    foreach ($jobs as $job) {
                        if ($job['target']===$gate && $job['state']==='sending') {$alreadySending=true;break;}
                    }
                    if (!$alreadySending) {
                        foreach ($jobs as $jobId=>&$job) {
                            if ($job['target']===$gate && $job['state']==='queued') {
                                $job['state']='sending';$job['started']=$now;
                                $sender=$gates[$job['sender']]??null;
                                if (!$sender) {$job['state']='failed';@unlink("$dir/$jobId.webp");break;}
                                $result=['job'=>['id'=>$jobId,'size'=>$job['size'],'sha256'=>$job['sha256'],
                                    'sender'=>['id'=>$job['sender'],'name'=>$sender['name'],'address'=>$sender['address']??null]]];
                                break;
                            }
                        }
                        unset($job);
                    }
                }
            } elseif ($action === 'download') {
                $job=$jobs[$id]??null;
                if (!$job || $job['target']!==$gate || $job['state']!=='sending') {$status=404;$result=['error'=>'missing'];}
                else {
                    $download=file_get_contents("$dir/$id.webp");
                    if (!is_string($download)||strlen($download)!==$job['size']||hash('sha256',$download)!==$job['sha256']) {
                        throw new RuntimeException('Invalid queued image');
                    }
                }
            } elseif ($action === 'finish') {
                $outcome=$body['outcome']??'';
                if (!in_array($outcome,['accepted','failed'],true) || !isset($jobs[$id]) || $jobs[$id]['target']!==$gate ||
                    !in_array($jobs[$id]['state'],['sending',$outcome],true)) {
                    $status=409;$result=['error'=>'invalid_result'];
                } else {
                    $jobs[$id]['state']=$outcome;
                    @unlink("$dir/$id.webp");
                    $result=['updated'=>true];
                }
            } else {$status=404;$result=['error'=>'not_found'];}
            $encoded=json_encode($state,JSON_THROW_ON_ERROR);
            if (file_put_contents("$path.tmp",$encoded)!==strlen($encoded)||!rename("$path.tmp",$path)) {
                throw new RuntimeException('Cannot save image queue');
            }
        } finally {fclose($lock);}
        if ($download!==null) {
            header('Content-Type: image/webp');
            header('Content-Length: '.strlen($download));
            echo $download;exit;
        }
        jsonReply($status,$result);
    } catch (Throwable $exception) {
        jsonReply(503,['error'=>'image_relay_unavailable']);
    }
}
