#!/usr/bin/env python3
"""
AntiHuman Web Server v2.0
==============================
Zero-dependency local HTTP server serving the interactive UI and REST API.
All endpoints are local-only — no data leaves your machine.

Endpoints:
    GET  /api/health   — Status, version, Ollama availability
    GET  /api/config   — Current backend configuration
    POST /api/clean    — Deterministic Fast Mode cleaning
    POST /api/rewrite  — Local Neural Mode rewriting (requires Ollama)
"""

import http.server
import socketserver
import os
import sys
import json
import re
import math
import time
import datetime
import threading
import urllib.request
import urllib.error
from antiwatermark.core import clean_text, validate_output, ImmunityShield
from antiwatermark.middleware import CleanLLM
from antiwatermark.backend import (
    BuiltinBackend, OllamaBackend,
    RewriteConfig, get_available_backends, BackendError, SecurityError
)

PORT = int(os.environ.get('ANTIWATERMARK_PORT', '8000'))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, 'web')
DATA_DIR = os.environ.get('ANTIWATERMARK_DATA_DIR') or os.path.join(BASE_DIR, 'data')
ANALYTICS_FILE = os.path.join(DATA_DIR, 'analytics.json')
LOCAL_CONFIG_FILE = os.path.join(DATA_DIR, 'config.json')
HISTORY_FILE = os.path.join(DATA_DIR, 'history.json')
PRESETS_FILE = os.path.join(DATA_DIR, 'presets.json')
LEARNING_FILE = os.path.join(DATA_DIR, 'learning.json')
ACTIVE_JOB_FILE = os.path.join(DATA_DIR, 'active_job.json')

_JOB_LOCK = threading.Lock()
_JOB_THREAD = None
_JOB_EVENTS = {}
_JOB_MEM = None

# Passive in-memory model health cache (10-min TTL, zero extra API calls on page load)
_MODEL_HEALTH = {}
_HEALTH_TTL_SEC = 600


def _record_model_health(provider, model, code, latency_ms=0, err=''):
    if not model:
        return
    key = f"{provider}:{model}"
    if code == 200:
        status = 'ok'
    elif code == 503:
        status = 'busy'
    elif code == 429:
        status = 'limited'
    else:
        status = 'down'
    _MODEL_HEALTH[key] = {
        'status': status,
        'code': int(code),
        'latency_ms': round(latency_ms),
        'error': (err or '')[:120],
        'ts': time.time(),
    }


def _get_model_health_map(provider):
    now = time.time()
    prefix = f"{provider}:"
    out = {}
    for k, v in list(_MODEL_HEALTH.items()):
        if now - float(v.get('ts', 0)) > _HEALTH_TTL_SEC:
            _MODEL_HEALTH.pop(k, None)
            continue
        if k.startswith(prefix):
            out[k[len(prefix):]] = v
    return out


def _load_active_job_disk():
    try:
        if os.path.exists(ACTIVE_JOB_FILE):
            with open(ACTIVE_JOB_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get('id'):
                return d
    except Exception:
        pass
    return None


def _save_active_job_disk(job):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(ACTIVE_JOB_FILE, 'w', encoding='utf-8') as f:
        json.dump(job, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(ACTIVE_JOB_FILE, 0o600)
    except Exception:
        pass


def _clear_active_job_disk():
    try:
        if os.path.exists(ACTIVE_JOB_FILE):
            os.remove(ACTIVE_JOB_FILE)
    except Exception:
        pass


def _split_chunks_server(text, max_chars=6000):
    if len(text) <= max_chars:
        return [text]
    paragraphs = re.split(r'\n{2,}', text)
    chunks = []
    current = ''

    def _push(piece):
        nonlocal current
        if not piece.strip():
            return
        if current and (len(current) + 2 + len(piece)) > max_chars:
            chunks.append(current.strip())
            current = piece
        else:
            current = f"{current}\n\n{piece}" if current else piece

    for para in paragraphs:
        if len(para) <= max_chars:
            _push(para)
        else:
            sents = re.findall(r'[^.!?]+[.!?]+\s*|[^.!?]+$', para) or [para]
            buf = ''
            for s in sents:
                if buf and (len(buf) + len(s)) > max_chars:
                    _push(buf.strip())
                    buf = s
                else:
                    buf += s
            if buf.strip():
                _push(buf.strip())
    if current.strip():
        chunks.append(current.strip())
    return chunks or [text]


def _verify_facts(source_text, output_text):
    """Pure-Python fact & token retention guard (0 API tokens).

    Checks that exact numbers, percentages, dollar figures, URLs, subreddits,
    code spans, and hyphenated/dotted technical tokens survive rewriting.
    """
    src = source_text or ''
    out = output_text or ''
    out_low = out.lower()

    found = []
    seen = set()

    def _add(tok):
        t = tok.strip('.,;:!?"\'()[]{}')
        if not t or len(t) < 2 and not t.isdigit():
            return
        k = t.lower()
        if k not in seen:
            seen.add(k)
            found.append(t)

    for m in re.findall(r'`([^`\n]{1,60})`', src):
        _add(m)
    for m in re.findall(r'https?://[^\s)\]]+', src):
        _add(m)
    for m in re.findall(r'\br/[A-Za-z0-9_]+\b', src):
        _add(m)
    # Hyphenated or dotted technical terms (data-nosnippet, robots.txt, max-image-preview)
    _PROSE_HYPHEN_SKIP = {
        'click-through', 'well-known', 'long-term', 'short-term', 'high-quality', 'low-cost',
        'real-time', 'non-native', 'self-hosted', 'fast-paced', 'ever-evolving', 'game-changer',
        'game-changing', 'cutting-edge', 'next-gen', 'world-class', 'best-in-class', 'hands-on',
        'step-by-step', 'end-to-end', 'built-in', 'up-to-date', 'full-time', 'part-time',
        'open-source', 'user-friendly', 'well-designed', 'well-structured', 'large-scale',
        'day-to-day', 'all-in-one', 'data-driven', 'high-level', 'long-form', 'short-form',
        'last-minute', 'non-refundable', 'pre-existing', 'in-depth', 'cross-platform',
    }
    for m in re.findall(r'\b[a-zA-Z]+(?:[-_][a-zA-Z0-9]+)+\b', src):
        if m.lower() not in _PROSE_HYPHEN_SKIP:
            _add(m)
    for m in re.findall(r'\b[a-zA-Z0-9]+\.(?:txt|xml|html|htm|js|css|json|md|csv|pdf|docx|py|com|org|dev|ai|io)\b', src):
        _add(m)
    # Numbers, percentages, dollar figures (ignore lone single-digit list markers if needed)
    for m in re.findall(r'(?:\$|€|£)?\d+(?:[.,]\d+)?%?', src):
        _add(m)

    if not found:
        return {'ok': True, 'score_pct': 100, 'total': 0, 'kept': 0, 'missing': []}

    missing = [tok for tok in found if tok.lower() not in out_low]
    kept = len(found) - len(missing)
    pct = round((kept / len(found)) * 100)
    return {
        'ok': len(missing) == 0,
        'score_pct': pct,
        'total': len(found),
        'kept': kept,
        'missing': missing[:10],
    }


def _public_job_snapshot(job):
    if not job:
        return None
    outputs = job.get('outputs') or []
    return {
        'id': job.get('id'),
        'status': job.get('status'),
        'provider': job.get('provider'),
        'mode': job.get('mode'),
        'domain': job.get('domain'),
        'length': job.get('length'),
        'model': job.get('model') or '',
        'routed_model': job.get('routed_model') or job.get('model') or '',
        'total_chunks': int(job.get('total_chunks') or 0),
        'completed_chunks': int(job.get('completed_chunks') or 0),
        'current_chunk': int(job.get('current_chunk') or 0),
        'input_text': job.get('input_text') or '',
        'partial_output': '\n\n'.join(p for p in outputs if p is not None and str(p).strip()),
        'variations': job.get('variations') or [],
        'is_learned': bool(job.get('is_learned')),
        'usage': job.get('usage') or {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
        'diagnostics': job.get('diagnostics') or {},
        'two_pass_note': job.get('two_pass_note') or '',
        'error': job.get('error') or '',
        'started_at': job.get('started_at') or '',
        'updated_at': job.get('updated_at') or '',
        'elapsed_ms': int((time.time() - float(job.get('started_ts') or time.time())) * 1000),
    }


def _job_worker(job_id, req_opts, cancel_event):
    """Background worker executing chunks sequentially, persisting progress after every chunk."""
    global _JOB_MEM
    chunks = req_opts['chunks']
    start_idx = int(req_opts.get('start_idx') or 0)
    provider = req_opts['provider']
    mode_name = 'gemini' if provider == 'gemini' else 'openrouter'
    api_url = f"http://127.0.0.1:{PORT}/api/rewrite"

    for idx in range(start_idx, len(chunks)):
        if cancel_event.is_set():
            with _JOB_LOCK:
                if _JOB_MEM and _JOB_MEM.get('id') == job_id:
                    _JOB_MEM['status'] = 'cancelled'
                    _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
                    _clear_active_job_disk()
            return

        with _JOB_LOCK:
            if not _JOB_MEM or _JOB_MEM.get('id') != job_id:
                return
            _JOB_MEM['current_chunk'] = idx + 1
            _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
            _save_active_job_disk(_JOB_MEM)

        payload = {
            'provider': provider,
            'text': chunks[idx],
            'base_url': req_opts.get('base_url') or '',
            'api_key': req_opts.get('api_key') or '',
            'model': req_opts.get('model') or '',
            'temperature': req_opts.get('temperature', 0.85),
            'timeout': req_opts.get('timeout', 60),
            'domain': req_opts.get('domain') or 'general',
            'length': req_opts.get('length') or 'normal',
            'custom_prompt': req_opts.get('custom_prompt') or '',
            'use_learned': bool(req_opts.get('use_learned')),
            'variations': int(req_opts.get('variations') or 4),
            'skip_log': True,
        }
        req = urllib.request.Request(
            api_url,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=max(30, int(payload['timeout']) + 15)) as resp:
                chunk_res = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', errors='ignore')
            try:
                err_msg = json.loads(err_body).get('error') or err_body[:200]
            except Exception:
                err_msg = err_body[:200]
            with _JOB_LOCK:
                if _JOB_MEM and _JOB_MEM.get('id') == job_id:
                    _JOB_MEM['status'] = 'error'
                    _JOB_MEM['error'] = str(err_msg)
                    _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
                    _save_active_job_disk(_JOB_MEM)
            return
        except Exception as e:
            with _JOB_LOCK:
                if _JOB_MEM and _JOB_MEM.get('id') == job_id:
                    _JOB_MEM['status'] = 'error'
                    _JOB_MEM['error'] = str(e)
                    _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
                    _save_active_job_disk(_JOB_MEM)
            return

        if cancel_event.is_set():
            with _JOB_LOCK:
                if _JOB_MEM and _JOB_MEM.get('id') == job_id:
                    _JOB_MEM['status'] = 'cancelled'
                    _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
                    _clear_active_job_disk()
            return

        pass1_text = (chunk_res.get('text') or '').strip()
        pass1_vars = [v.strip() for v in (chunk_res.get('variations') or [pass1_text]) if (v or '').strip()]
        if not pass1_vars and pass1_text:
            pass1_vars = [pass1_text]
        final_chunk_text = pass1_text
        pass2_vars = list(pass1_vars)
        pass2_note = ''

        # Optional Quality-Gated Pass 2 (cross-model polish + strict fact-lock fallback)
        if req_opts.get('two_pass') and pass1_vars:
            cfg = _load_local_config()
            p2_provider = 'custom' if provider == 'gemini' else 'gemini'
            has_p2_key = bool((cfg.get('api_key') or os.environ.get('OPENROUTER_API_KEY') or '').strip()) if p2_provider == 'custom' else bool((cfg.get('gemini_api_key') or os.environ.get('GEMINI_API_KEY') or '').strip())
            if has_p2_key:
                p2_count = len(pass1_vars)
                if p2_count > 1:
                    p2_input = '\n\n'.join(f"<<<AW_VAR_{i + 1}>>>\n{v}" for i, v in enumerate(pass1_vars))
                    p2_prompt = (
                        f"Lightly re-polish EACH of the {p2_count} drafts below into smooth, natural human phrasing so a DIFFERENT model's word choices replace the first pass. "
                        "STRICT: keep EVERY exact number, percentage, URL, subreddit, code span, HTML attribute, and technical term unchanged. "
                        "Never add markdown backticks unless they already existed in that draft. "
                        "Use plain everyday words, clean grammar and spelling, smooth readable sentence flow (not choppy fragments), minimal natural punctuation, zero AI buzzwords, zero em dashes, zero added facts. "
                        f"Preserve the exact same {p2_count} markers (<<<AW_VAR_1>>> through <<<AW_VAR_{p2_count}>>>) and return ONLY the polished drafts."
                    )
                else:
                    p2_input = pass1_vars[0]
                    p2_prompt = (
                        "Lightly re-polish the draft below into smooth, natural human phrasing so a DIFFERENT model's word choices replace the first pass. "
                        "STRICT: keep EVERY exact number, percentage, URL, subreddit, code span, HTML attribute, and technical term unchanged. "
                        "Never add markdown backticks unless they already existed in the draft. "
                        "Use plain everyday words, clean grammar and spelling, smooth readable sentence flow (not choppy fragments), minimal natural punctuation, zero AI buzzwords, zero em dashes, zero added facts. "
                        "Return ONLY the final text."
                    )
                p2_payload = {
                    'provider': p2_provider,
                    'text': p2_input,
                    'model': (cfg.get('model') if p2_provider == 'custom' else cfg.get('gemini_model')) or ('openrouter/free' if p2_provider == 'custom' else 'gemini-3.5-flash-lite'),
                    'base_url': cfg.get('base_url') or 'https://openrouter.ai/api/v1',
                    'temperature': 0.85,
                    'timeout': req_opts.get('timeout', 60),
                    'domain': req_opts.get('domain') or 'general',
                    'length': req_opts.get('length') or 'normal',
                    'custom_prompt': p2_prompt,
                    'use_learned': bool(req_opts.get('use_learned')),
                    'variations': p2_count,
                    'skip_log': True,
                }
                p2_req = urllib.request.Request(
                    api_url,
                    data=json.dumps(p2_payload).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                try:
                    with urllib.request.urlopen(p2_req, timeout=max(30, int(p2_payload['timeout']) + 15)) as p2_resp:
                        p2_res = json.loads(p2_resp.read().decode('utf-8'))
                    p2_u = p2_res.get('usage') or {}
                    chunk_res['usage'] = {
                        'prompt_tokens': int((chunk_res.get('usage') or {}).get('prompt_tokens') or 0) + int(p2_u.get('prompt_tokens') or 0),
                        'completion_tokens': int((chunk_res.get('usage') or {}).get('completion_tokens') or 0) + int(p2_u.get('completion_tokens') or 0),
                        'total_tokens': int((chunk_res.get('usage') or {}).get('total_tokens') or 0) + int(p2_u.get('total_tokens') or 0),
                    }
                    raw_cand_vars = [v.strip() for v in (p2_res.get('variations') or [p2_res.get('text') or '']) if (v or '').strip()]
                    if p2_count > 1 and len(raw_cand_vars) == 1:
                        # Re-parse with original chunk word count in case Pass 2 dropped markers
                        raw_cand_vars = _parse_variations(raw_cand_vars[0], expected=p2_count, source_words=len(chunks[idx].split()))

                    src_words_n = max(1, len(chunks[idx].split()))
                    is_long = (req_opts.get('length') or 'normal').lower() == 'long'
                    max_allowed_w = max(round(src_words_n * 2.4), src_words_n + 60) if is_long else max(round(src_words_n * 1.85), src_words_n + 45)
                    accepted_vars = []
                    accepted_count = 0
                    reject_reason = ''

                    for vi, p1_v in enumerate(pass1_vars):
                        if vi >= len(raw_cand_vars):
                            accepted_vars.append(p1_v)
                            continue
                        cand_v = _strip_spurious_backticks(chunks[idx], raw_cand_vars[vi])
                        fc1 = _verify_facts(chunks[idx], p1_v)
                        fc2 = _verify_facts(chunks[idx], cand_v)
                        cand_w = len(cand_v.split())
                        p1_w = max(1, len(p1_v.split()))
                        too_short = cand_w < max(5, int(p1_w * 0.55))
                        too_long = cand_w > max_allowed_w
                        if cand_v and not too_short and not too_long and fc2['kept'] >= fc1['kept']:
                            accepted_vars.append(cand_v)
                            accepted_count += 1
                        else:
                            accepted_vars.append(p1_v)
                            if not reject_reason:
                                if too_short:
                                    reject_reason = 'Pass 2 was too short'
                                elif too_long:
                                    reject_reason = f'Pass 2 bloated ({cand_w}w vs {src_words_n}w)'
                                else:
                                    reject_reason = f"Pass 2 dropped: {', '.join(fc2['missing'][:3])}"

                    pass2_vars = accepted_vars or list(pass1_vars)
                    final_chunk_text = pass2_vars[0]
                    eng_name = p2_res.get('engine') or p2_provider
                    if accepted_count == p2_count:
                        lbl = f"{accepted_count}/{p2_count} vars · " if p2_count > 1 else ""
                        pass2_note = f"2-Pass OK ({lbl}{eng_name})"
                    elif accepted_count > 0:
                        pass2_note = f"2-Pass partial ({accepted_count}/{p2_count} vars · {eng_name})"
                    else:
                        pass2_note = f"Kept Pass 1 ({reject_reason or 'gate rejected'})"
                except Exception as e:
                    pass2_note = f"Kept Pass 1 (Pass 2 unavailable: {str(e)[:60]})"
            else:
                pass2_note = f"Kept Pass 1 (add {'OpenRouter' if p2_provider == 'custom' else 'Gemini'} key for 2-Pass)"

        with _JOB_LOCK:
            if not _JOB_MEM or _JOB_MEM.get('id') != job_id:
                return
            _JOB_MEM['outputs'].append(final_chunk_text)
            _JOB_MEM['completed_chunks'] = len(_JOB_MEM['outputs'])
            u = chunk_res.get('usage') or {}
            _JOB_MEM['usage']['prompt_tokens'] += int(u.get('prompt_tokens') or 0)
            _JOB_MEM['usage']['completion_tokens'] += int(u.get('completion_tokens') or 0)
            _JOB_MEM['usage']['total_tokens'] += int(u.get('total_tokens') or 0)
            if len(chunks) == 1:
                _JOB_MEM['variations'] = pass2_vars
            else:
                _JOB_MEM['variations'] = ['\n\n'.join(_JOB_MEM['outputs'])]
            _JOB_MEM['is_learned'] = bool(chunk_res.get('is_learned'))
            _JOB_MEM['routed_model'] = chunk_res.get('engine') or _JOB_MEM.get('model') or ''
            _JOB_MEM['diagnostics'] = chunk_res.get('diagnostics') or _JOB_MEM.get('diagnostics') or {}
            if pass2_note:
                _JOB_MEM['two_pass_note'] = pass2_note
            _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
            _save_active_job_disk(_JOB_MEM)

    # All chunks finished! Persist analytics + history immediately on disk
    with _JOB_LOCK:
        if not _JOB_MEM or _JOB_MEM.get('id') != job_id:
            return
        combined = '\n\n'.join(p for p in _JOB_MEM['outputs'] if p.strip())
        _, pre_sc = clean_text(_JOB_MEM['input_text'], humanize=False)
        _, out_sc = clean_text(combined, humanize=False)
        fact_res = _verify_facts(_JOB_MEM['input_text'], combined)
        total_tok = int(_JOB_MEM['usage'].get('total_tokens') or 0)
        prev_trunc = (_JOB_MEM.get('diagnostics') or {}).get('truncated_warning', '')
        _JOB_MEM['diagnostics'] = {
            'invisible_chars_removed': out_sc.get('invisible_chars_removed', 0),
            'cliches_replaced': out_sc.get('cliches_replaced', 0),
            'human_confidence_pct': out_sc.get('human_confidence_pct', 100.0),
            'pattern_risk_level': out_sc.get('pattern_risk_level', 'Low'),
            'sentence_count': out_sc.get('sentence_count', 0),
            'total_words': out_sc.get('total_words', 0),
            'detected_markers': out_sc.get('detected_markers', {}),
            'style_hints': out_sc.get('style_hints', []),
            'fact_check': fact_res,
            'truncated_warning': prev_trunc,
        }
        _record_analytics({
            'mode': mode_name,
            'preset': _JOB_MEM['domain'],
            'model': _JOB_MEM.get('routed_model') or _JOB_MEM.get('model') or '',
            'input_words': len(_JOB_MEM['input_text'].split()),
            'output_words': len(combined.split()),
            'invisible_chars_removed': out_sc.get('invisible_chars_removed', 0),
            'cliches_replaced': out_sc.get('cliches_replaced', 0),
            'score': out_sc.get('human_confidence_pct', 100.0),
            'total_tokens': total_tok,
            'markers': pre_sc.get('detected_markers', {}),
        })
        _record_history(
            mode_name,
            _JOB_MEM['domain'],
            _JOB_MEM.get('routed_model') or _JOB_MEM.get('model') or '',
            _JOB_MEM['length'],
            _JOB_MEM['input_text'],
            combined,
            total_tok,
        )
        _JOB_MEM['status'] = 'done'
        _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
        # Clear disk file once done & saved in History so a fresh reload won't prompt to resume
        _clear_active_job_disk()


def _load_custom_presets():
    try:
        if os.path.exists(PRESETS_FILE):
            with open(PRESETS_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def _save_custom_presets(presets):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(PRESETS_FILE, 'w', encoding='utf-8') as f:
        json.dump(presets, f, ensure_ascii=False, indent=2)


LEARNING_DIR = os.path.join(DATA_DIR, 'learning')


def _safe_preset_key(preset):
    k = re.sub(r'[^a-z0-9_-]', '_', (preset or 'practitioner').lower().strip()).strip('_')
    return k or 'practitioner'


def _preset_learning_path(preset):
    return os.path.join(LEARNING_DIR, f"{_safe_preset_key(preset)}.json")


def _load_preset_learning(preset):
    key = _safe_preset_key(preset)
    path = _preset_learning_path(key)
    try:
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return None


def _save_preset_learning(preset, prof):
    os.makedirs(LEARNING_DIR, exist_ok=True)
    path = _preset_learning_path(preset)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(prof, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass


def _delete_preset_learning(preset):
    path = _preset_learning_path(preset)
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass
    # Also drop from legacy single file if present
    if os.path.exists(LEARNING_FILE):
        try:
            with open(LEARNING_FILE, 'r', encoding='utf-8') as f:
                legacy = json.load(f)
            if isinstance(legacy, dict) and _safe_preset_key(preset) in legacy:
                legacy.pop(_safe_preset_key(preset), None)
                with open(LEARNING_FILE, 'w', encoding='utf-8') as f:
                    json.dump(legacy, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


def _load_learning():
    """Load all per-preset profiles from data/learning/*.json (auto-merging legacy file if any)."""
    out = {}
    if os.path.exists(LEARNING_FILE):
        try:
            with open(LEARNING_FILE, 'r', encoding='utf-8') as f:
                legacy = json.load(f)
            if isinstance(legacy, dict):
                for k, v in legacy.items():
                    if isinstance(v, dict):
                        out[_safe_preset_key(k)] = v
        except Exception:
            pass
    if os.path.isdir(LEARNING_DIR):
        for fname in sorted(os.listdir(LEARNING_DIR)):
            if not fname.endswith('.json'):
                continue
            key = fname[:-5]
            try:
                with open(os.path.join(LEARNING_DIR, fname), 'r', encoding='utf-8') as f:
                    prof = json.load(f)
                if isinstance(prof, dict):
                    out[key] = prof
            except Exception:
                pass
    return out


def _save_learning(data):
    """Save dict of preset profiles into individual data/learning/<preset>.json files."""
    if not isinstance(data, dict):
        return
    for k, prof in data.items():
        if isinstance(prof, dict):
            _save_preset_learning(k, prof)


def _analyze_style_features(text):
    """Compute measurable writing style signals locally (0 API tokens)."""
    text = (text or '').strip()
    sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]
    word_counts = [len(s.split()) for s in sentences] or [0]
    n_sents = max(1, len(word_counts))
    avg_len = sum(word_counts) / n_sents
    if len(word_counts) > 1:
        var = sum((w - avg_len) ** 2 for w in word_counts) / (len(word_counts) - 1)
        burstiness = math.sqrt(var)
    else:
        burstiness = 0.0
    short_pct = round((sum(1 for w in word_counts if w <= 8) / n_sents) * 100, 1)
    med_pct = round((sum(1 for w in word_counts if 9 <= w <= 17) / n_sents) * 100, 1)
    long_pct = round((sum(1 for w in word_counts if w >= 18) / n_sents) * 100, 1)
    alpha_words = re.findall(r"[A-Za-z']+", text)
    total_words = max(1, len(text.split()))
    avg_word_len = round(sum(len(w) for w in alpha_words) / max(1, len(alpha_words)), 2)
    contractions = len(re.findall(r"\b\w+['’](?:t|re|ve|ll|d|s|m)\b", text, flags=re.IGNORECASE))
    em_dashes = text.count('—') + text.count('--')
    return {
        'avg_sentence_words': round(avg_len, 2),
        'burstiness': round(burstiness, 2),
        'short_pct': short_pct,
        'med_pct': med_pct,
        'long_pct': long_pct,
        'avg_word_len': avg_word_len,
        'contraction_rate': round(contractions / total_words, 4),
        'em_dash_count': em_dashes,
        'word_count': total_words,
    }


def _empty_preset_profile(key):
    return {
        'preset': key,
        'copies': 0,
        'likes': 0,
        'dislikes': 0,
        'learned_wins': 0,
        'learned_losses': 0,
        'variation_picks': {},
        'samples': 0,
        'avg_sentence_words': 0.0,
        'avg_burstiness': 0.0,
        'avg_short_pct': 0.0,
        'avg_med_pct': 0.0,
        'avg_long_pct': 0.0,
        'avg_word_len': 0.0,
        'avg_contraction_rate': 0.0,
        'em_dash_free_rate': 1.0,
        'benchmark_score': 0.0,
        'chosen': [],         # up to 200 liked/copied outputs saved on disk (0 token cost at runtime!)
        'pairs': [],          # up to 200 contrastive {chosen, rejected[]} pairs (offline distill only!)
        'dna_text': '',       # compressed ~55-80 token Style DNA card compiled on demand
        'dna_version': 0,
        'dna_est_tokens': 0,
        'distilled_sample_count': 0,
        'distilled_at': '',
        'dna_history': [],    # previous versions for 1-click rollback
    }


def _record_learning_feedback(preset, output_text, action='copy', variation_index=0, source_is_learned=False, input_words=0, rejected_texts=None):
    """Record local feedback + contrastive pairs (unchosen siblings are NOT counted as dislikes)."""
    if os.environ.get('ANTIWATERMARK_DISABLE_ANALYTICS') == '1':
        return {}
    key = _safe_preset_key(preset)
    prof = _load_preset_learning(key) or _load_learning().get(key) or _empty_preset_profile(key)
    for k, v in _empty_preset_profile(key).items():
        prof.setdefault(k, v)

    if action == 'copy':
        prof['copies'] = int(prof.get('copies', 0)) + 1
        prof['likes'] = int(prof.get('likes', 0)) + 1
        if source_is_learned:
            prof['learned_wins'] = int(prof.get('learned_wins', 0)) + 1
    elif action == 'like':
        prof['likes'] = int(prof.get('likes', 0)) + 1
        if source_is_learned:
            prof['learned_wins'] = int(prof.get('learned_wins', 0)) + 1
    elif action == 'dislike':
        prof['dislikes'] = int(prof.get('dislikes', 0)) + 1
        if source_is_learned:
            prof['learned_losses'] = int(prof.get('learned_losses', 0)) + 1

    if action in ('copy', 'like') and (output_text or '').strip():
        vi = str(variation_index)
        vp = prof.setdefault('variation_picks', {})
        vp[vi] = int(vp.get(vi, 0)) + 1

        feats = _analyze_style_features(output_text)
        n = int(prof.get('samples', 0))
        new_n = n + 1
        prof['avg_sentence_words'] = round((float(prof.get('avg_sentence_words', 0.0)) * n + feats['avg_sentence_words']) / new_n, 2)
        prof['avg_burstiness'] = round((float(prof.get('avg_burstiness', 0.0)) * n + feats['burstiness']) / new_n, 2)
        prof['avg_short_pct'] = round((float(prof.get('avg_short_pct', 0.0)) * n + feats['short_pct']) / new_n, 1)
        prof['avg_med_pct'] = round((float(prof.get('avg_med_pct', 0.0)) * n + feats['med_pct']) / new_n, 1)
        prof['avg_long_pct'] = round((float(prof.get('avg_long_pct', 0.0)) * n + feats['long_pct']) / new_n, 1)
        prof['avg_word_len'] = round((float(prof.get('avg_word_len', 0.0)) * n + feats['avg_word_len']) / new_n, 2)
        prof['avg_contraction_rate'] = round((float(prof.get('avg_contraction_rate', 0.0)) * n + feats['contraction_rate']) / new_n, 4)
        no_em = 1.0 if feats['em_dash_count'] == 0 else 0.0
        prof['em_dash_free_rate'] = round((float(prof.get('em_dash_free_rate', 1.0)) * n + no_em) / new_n, 3)
        prof['samples'] = new_n

        # Save chosen sample locally (up to 200; deduplicated by first 80 chars)
        snippet = output_text.strip()[:900]
        sig = snippet[:80]
        chosen_list = [e for e in (prof.get('chosen') or []) if e.get('text', '')[:80] != sig]
        chosen_list.insert(0, {
            'text': snippet,
            'burstiness': feats['burstiness'],
            'word_len': feats['avg_word_len'],
            'action': action,
            'variation': int(variation_index),
            'timestamp': datetime.datetime.now().isoformat(timespec='seconds'),
        })
        prof['chosen'] = chosen_list[:200]

        # Save unchosen sibling variations as contrastive pairs (offline distill only — NOT counted as dislikes!)
        rej_clean = [str(r).strip()[:600] for r in (rejected_texts or []) if str(r).strip() and str(r).strip()[:80] != sig]
        if rej_clean:
            pairs = prof.get('pairs') or []
            pairs.insert(0, {
                'chosen': snippet[:600],
                'rejected': rej_clean[:3],
                'contrast_score': round(feats['burstiness'], 2),
                'timestamp': datetime.datetime.now().isoformat(timespec='seconds'),
            })
            prof['pairs'] = pairs[:200]

    # Honest benchmark score (0-100): 60% approval (likes vs explicit dislikes), 25% burstiness, 15% clean punctuation
    pos = int(prof.get('likes', 0))
    neg = int(prof.get('dislikes', 0))
    total_votes = pos + neg
    win_rate = (pos / total_votes) if total_votes > 0 else 0.0
    burst_bonus = min(1.0, float(prof.get('avg_burstiness', 0.0)) / 9.0)
    em_bonus = float(prof.get('em_dash_free_rate', 1.0))
    prof['benchmark_score'] = round((win_rate * 60.0) + (burst_bonus * 25.0) + (em_bonus * 15.0), 1)
    prof['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
    _save_preset_learning(key, prof)
    return prof


def _build_learned_addon(preset):
    """Ultra-lean runtime injection (~50-80 tokens). NEVER dumps raw history or exemplars every call."""
    key = _safe_preset_key(preset)
    prof = _load_preset_learning(key) or _load_learning().get(key)
    if not prof or int(prof.get('samples', 0)) < 1:
        return ''
    dna = (prof.get('dna_text') or '').strip()
    stats_line = (
        f"rhythm: short {prof.get('avg_short_pct', 0)}% / med {prof.get('avg_med_pct', 0)}% / long {prof.get('avg_long_pct', 0)}% "
        f"| avg_sent:{prof.get('avg_sentence_words', 14)}w | std>={max(5.5, float(prof.get('avg_burstiness', 7.0)))} "
        f"| word_len:{prof.get('avg_word_len', 4.8)} | contractions:{round(float(prof.get('avg_contraction_rate', 0.02)) * 100, 1)}%"
    )
    if float(prof.get('em_dash_free_rate', 1.0)) >= 0.7:
        stats_line += " | em_dash:0"
    if dna:
        ver = prof.get('dna_version', 1)
        return (
            f"\n<learned_dna preset=\"{key}\" v=\"{ver}\" score=\"{prof.get('benchmark_score', 0)}\" n=\"{prof.get('samples', 0)}\">\n"
            f"{stats_line}\n"
            f"{dna}\n"
            f"</learned_dna>"
        )
    # Not distilled yet -> numeric fingerprint ONLY (~35 tokens, zero exemplar bloat!)
    return (
        f"\n<learned_style preset=\"{key}\" score=\"{prof.get('benchmark_score', 0)}\" n=\"{prof.get('samples', 0)}\">\n"
        f"{stats_line}\n"
        f"</learned_style>"
    )


def _variation_instruction(num_vars, preset='general'):
    key = (preset or 'general').lower().strip()
    grounding = (
        "Keep every fact, number, name, URL, and HTML attribute exact from the user text. "
        "Do NOT invent anything or flip meaning."
    )
    human_craft = (
        "STYLE CORE:\n"
        "- Simple everyday words first (use, keep, stop, put, fix, show); formal terms only if the preset requires them.\n"
        "- Uneven natural sentence rhythm: mix short, medium, and longer sentences, but keep every sentence smooth and readable (no choppy fragments).\n"
        "- Clean grammar and spelling. Natural light punctuation (avoid needless colons, semicolons, em dashes, or added backticks).\n"
        "- Zero AI buzzwords, no filler intros or wrap-ups.\n"
        "- Honest uncertainty where the source varies (often, usually, can, if) — no robotic hedges.\n"
        "- Match ONLY the active preset's register and flow.\n"
        f"- {grounding}"
    )
    # Concrete 1-shot human contrast (skipped for academic so casual voice doesn't leak)
    example = ''
    if key != 'academic':
        example = (
            "\nEXAMPLE (style feel only — do NOT copy facts):\n"
            'Input: "Enable gzip compression on your web server to decrease payload transfer time. '
            'Users frequently misconfigure it by compressing already-compressed image formats."\n'
            'Output: "Turn on gzip on your server so pages load faster. Just skip images that are already '
            'compressed. That mistake wastes CPU and comes up often in server tuning threads."\n'
        )
    if num_vars <= 1:
        return f"\n{human_craft}\n{example}"

    if key == 'practitioner':
        var_specs = (
            "1) Direct answer or root cause first, plain practitioner tone.\n"
            "2) Uneven rhythm mixing a short sentence with medium and longer lines.\n"
            "3) Plain teammate explanation (crisp, direct voice).\n"
            "4) Outcome-first order, leading with what happens and then the fix."
        )
    elif key == 'business':
        var_specs = (
            "1) Main takeaway, decision, or request in line 1, then concise support.\n"
            "2) Scannable rhythm pairing a short main point with concrete detail.\n"
            "3) Plain executive English in active voice, zero buzzwords.\n"
            "4) Context, then the issue, then the clear action."
        )
    elif key == 'academic':
        var_specs = (
            "1) Natural scholarly flow matching the source's order and citations.\n"
            "2) Varied sentence lengths and clause structure (formal, zero contractions).\n"
            "3) Plainer analytical verbs with calibrated hedging.\n"
            "4) Slightly reordered emphasis across existing evidence."
        )
    elif key == 'casual':
        var_specs = (
            "1) Everyday plain English following source order, zero slang, clean grammar.\n"
            "2) Natural daily rhythm mixing short, medium, and slightly longer sentences.\n"
            "3) Clear spoken phrasing as if explaining plainly across a table.\n"
            "4) Fresh daily-use wording with varied sentence openings."
        )
    else:
        var_specs = (
            "1) Natural flow following the source's order in the preset's voice.\n"
            "2) Uneven human rhythm mixing short, medium, and longer sentences.\n"
            "3) Fresh everyday phrasing in the exact same preset register.\n"
            "4) Lightly varied sentence grouping and flow."
        )

    return (
        f"\n{human_craft}\n{example}\n"
        f"OUTPUT FORMAT: Return EXACTLY {num_vars} genuinely DIFFERENT rewrites of the user text, separated ONLY by the exact delimiter lines below.\n"
        f"Angles to use (NEVER echo these labels or descriptions in your output):\n"
        f"{var_specs}\n"
        "Delimiters:\n"
        + "\n".join(f"<<<AW_VAR_{i}>>>" for i in range(1, num_vars + 1))
    )


def _strip_em_dashes(text):
    """Replace only em dashes (U+2014) outside shielded code/URLs/LaTeX. Leaves bullets, hyphens, and en dashes untouched."""
    if not text or '\u2014' not in text:
        return text
    out = re.sub(r'(?m)^([ \t]*)\u2014[ \t]+', r'\1- ', text)
    out = re.sub(r'([,:;.(])[ \t]*\u2014[ \t]*', r'\1 ', out)
    out = re.sub(r'[ \t]*\u2014[ \t]*([,.;:!?)])', r'\1', out)
    out = re.sub(r'[ \t]*\u2014[ \t]*$', '', out, flags=re.MULTILINE)
    out = re.sub(r'[ \t]*\u2014[ \t]*', ', ', out)
    return out


def _strip_spurious_backticks(source_text, output_text):
    """Unwrap inline `code` backticks added by an LLM if the source text had zero backticks."""
    if not output_text or '`' in (source_text or ''):
        return output_text
    # Only unwrap single-backtick inline spans; never touch fenced ``` blocks
    return re.sub(r'(?<!`)`([^`\n]{1,80})`(?!`)', r'\1', output_text)


def _strip_var_markers(text):
    """Remove any leftover AW_VAR tags and leaked 'Variation N:' labels/instruction echoes."""
    cleaned = re.sub(r'(?:^|\n)\s*(?:\*\*)?<{0,4}\s*AW_VAR_\d+\s*>{0,4}(?:\*\*)?\s*(?=\n|$)', '\n', text or '')
    cleaned = re.sub(r'<{1,4}\s*AW_VAR_\d+\s*>{1,4}', '', cleaned)
    # Drop leaked instruction-echo line like "Variation 1: Everyday plain English following source order..."
    cleaned = re.sub(
        r'^\s*[-*•]?\s*(?:\*\*)?(?:Variation|Rewrite|Option|Draft)\s+\d+(?:\*\*)?\s*[:.\-]\s*'
        r'(?:Everyday plain English|Natural (?:daily |scholarly )?(?:rhythm|flow)|Clear spoken phrasing|'
        r'Fresh (?:daily-use|everyday)|Direct answer|Uneven (?:human )?rhythm|Plain (?:teammate|executive)|'
        r'Outcome|Main takeaway|BLUF|Scannable rhythm|Minto|Context,\s*then|Varied sentence|Plainer analytical|'
        r'Slightly reordered|Lightly varied)[^\n]*\n+',
        '',
        cleaned,
        flags=re.IGNORECASE,
    )
    # Strip bare leading "- Variation 1: " / "Variation 1: " prefix right before prose
    cleaned = re.sub(r'^\s*[-*•]?\s*(?:\*\*)?Variation\s+\d+(?:\*\*)?\s*[:.\-]\s*', '', cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _parse_variations(raw_out, expected=1, source_words=None):
    raw_out = (raw_out or '').strip()
    if not raw_out:
        return []
    if expected <= 1:
        single = _strip_var_markers(raw_out)
        return [single] if single else []
    # Tolerate malformed bracket counts like <<AW_VAR_1>>, <<<AW_VAR_1>>, <<<AW_VAR_1>>>, **<<<AW_VAR_1>>>**
    parts = re.split(r'(?:\*\*)?<{1,4}\s*AW_VAR_\d+\s*>{1,4}(?:\*\*)?:?\s*', raw_out, flags=re.IGNORECASE)
    cleaned = [_strip_var_markers(p) for p in parts if _strip_var_markers(p)]
    if len(cleaned) >= 2:
        return cleaned[:expected]
    # Fallback 1: split if model returned numbered headers like "Variation 1:" or "**Variation 1**"
    alt = re.split(r'(?:^|\n)\s*(?:\*\*)?Variation\s+\d+[:\.\-\s]*(?:\*\*)?\s*\n?', raw_out, flags=re.IGNORECASE)
    alt_clean = [_strip_var_markers(p) for p in alt if _strip_var_markers(p)]
    if len(alt_clean) >= 2:
        return alt_clean[:expected]
    # Fallback 2: if model returned N plain paragraphs totaling ~N× source_words with no markers
    if source_words and source_words >= 15:
        paras = [_strip_var_markers(p) for p in re.split(r'\n\s*\n+', raw_out) if _strip_var_markers(p)]
        total_w = len(raw_out.split())
        if len(paras) >= 2 and total_w >= source_words * 1.9 and len(paras) == expected:
            para_ws = [len(p.split()) for p in paras]
            if all(source_words * 0.45 <= pw <= source_words * 1.85 for pw in para_ws):
                return paras[:expected]
    fallback = _strip_var_markers(raw_out)
    return [fallback] if fallback else []


def _filter_complete_variations(variations, source_words, length_mode='normal'):
    """Drop truncated variations when complete ones exist, rejoin split single rewrites, or emit a warning."""
    vars_clean = [v for v in (variations or []) if v and v.strip()]
    if not vars_clean or not source_words or source_words < 30:
        return vars_clean, ''
    mode = (length_mode or 'normal').lower()
    if mode == 'concise':
        min_w = max(8, int(source_words * 0.30))
    elif mode == 'long':
        min_w = max(15, int(source_words * 0.90))
    else:
        min_w = max(10, int(source_words * 0.65))

    complete = [v for v in vars_clean if len(v.split()) >= min_w]
    if complete:
        return complete, ''

    # Model mistakenly placed <<<AW_VAR_N>>> between paragraphs of a single rewrite
    if len(vars_clean) >= 2 and mode != 'concise':
        total_w = sum(len(v.split()) for v in vars_clean)
        if source_words * 0.80 <= total_w <= source_words * 1.35:
            return ['\n\n'.join(vars_clean)], ''

    best = max(vars_clean, key=lambda v: len(v.split()))
    best_w = len(best.split())
    warning = f"Incomplete output ({best_w}/{source_words}w) - model dropped part of your input. Re-run or switch model."
    ordered = [best] + [v for v in vars_clean if v is not best]
    return ordered, warning


def _load_history():
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                items = json.load(f)
            if isinstance(items, list):
                return items
    except Exception:
        pass
    return []


def _save_history(items):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(HISTORY_FILE, 0o600)
    except Exception:
        pass


def _record_history(mode, preset, model, length_mode, input_text, output_text, total_tokens=0):
    if os.environ.get('ANTIWATERMARK_DISABLE_ANALYTICS') == '1':
        return
    if not (output_text or '').strip():
        return
    items = _load_history()
    now = datetime.datetime.now()
    item_id = f"{int(time.time() * 1000)}"
    items.insert(0, {
        'id': item_id,
        'timestamp': now.isoformat(timespec='seconds'),
        'mode': mode,
        'preset': preset or 'practitioner',
        'model': model or '',
        'length': length_mode or 'normal',
        'input_words': len((input_text or '').split()),
        'output_words': len((output_text or '').split()),
        'total_tokens': int(total_tokens or 0),
        'input_text': (input_text or '')[:15000],
        'output_text': (output_text or '')[:20000],
    })
    _save_history(items[:50])


def _load_local_config():
    try:
        if os.path.exists(LOCAL_CONFIG_FILE):
            with open(LOCAL_CONFIG_FILE, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                return cfg
    except Exception:
        pass
    return {
        'base_url': 'https://openrouter.ai/api/v1',
        'model': 'openrouter/free',
        'api_key': '',
        'gemini_model': 'gemini-3.5-flash-lite',
        'gemini_api_key': '',
    }


def _save_local_config(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOCAL_CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(LOCAL_CONFIG_FILE, 0o600)
    except Exception:
        pass


def _mask_key(key):
    key = (key or '').strip()
    if not key:
        return ''
    if len(key) <= 10:
        return '•' * len(key)
    return f"{key[:8]}…{key[-4:]}"


def _empty_analytics():
    return {
        'totals': {
            'runs': 0,
            'input_words': 0,
            'output_words': 0,
            'invisible_chars_removed': 0,
            'cliches_replaced': 0,
            'openrouter_tokens': 0,
            'gemini_tokens': 0,
            'ollama_tokens': 0,
        },
        'daily': {},     # YYYY-MM-DD -> {runs, words, tokens}
        'markers': {},   # word/phrase -> count
        'logs': [],      # recent 100 runs
    }


def _load_analytics():
    try:
        if os.path.exists(ANALYTICS_FILE):
            with open(ANALYTICS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict) and 'totals' in data:
                return data
    except Exception:
        pass
    return _empty_analytics()


def _save_analytics(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(ANALYTICS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _compute_streak(daily):
    today = datetime.date.today()
    streak = 0
    cursor = today
    # Allow streak to stay alive if user hasn't run today yet but ran yesterday
    if cursor.isoformat() not in daily:
        cursor = today - datetime.timedelta(days=1)
    while cursor.isoformat() in daily:
        streak += 1
        cursor -= datetime.timedelta(days=1)
    return streak


def _flatten_markers(markers):
    """Turn {'English': ['delve', 'tapestry']} or ['delve'] into [(word, count), ...]."""
    if not markers:
        return []
    out = []
    if isinstance(markers, dict):
        for k, v in markers.items():
            if isinstance(v, list):
                for item in v:
                    w = str(item).lower().strip()
                    if w:
                        out.append((w, 1))
            elif isinstance(v, (int, float)):
                w = str(k).lower().strip()
                if w:
                    out.append((w, int(v) or 1))
            elif v:
                out.append((str(v).lower().strip(), 1))
    elif isinstance(markers, list):
        for item in markers:
            w = str(item).lower().strip()
            if w:
                out.append((w, 1))
    return out


def _record_analytics(entry):
    if os.environ.get('ANTIWATERMARK_DISABLE_ANALYTICS') == '1':
        return _load_analytics()
    data = _load_analytics()
    now = datetime.datetime.now()
    date_key = now.strftime('%Y-%m-%d')

    mode = (entry.get('mode') or 'fast').lower()
    in_words = int(entry.get('input_words') or 0)
    out_words = int(entry.get('output_words') or 0)
    invis = int(entry.get('invisible_chars_removed') or 0)
    cliches = int(entry.get('cliches_replaced') or 0)
    total_tokens = int(entry.get('total_tokens') or 0)
    marker_items = _flatten_markers(entry.get('markers'))

    t = data['totals']
    t['runs'] = int(t.get('runs', 0)) + 1
    t['input_words'] = int(t.get('input_words', 0)) + in_words
    t['output_words'] = int(t.get('output_words', 0)) + out_words
    t['invisible_chars_removed'] = int(t.get('invisible_chars_removed', 0)) + invis
    t['cliches_replaced'] = int(t.get('cliches_replaced', 0)) + cliches
    if mode in ('api', 'openrouter'):
        t['openrouter_tokens'] = int(t.get('openrouter_tokens', 0)) + total_tokens
    elif mode == 'gemini':
        t['gemini_tokens'] = int(t.get('gemini_tokens', 0)) + total_tokens
    elif mode in ('ollama', 'neural'):
        t['ollama_tokens'] = int(t.get('ollama_tokens', 0)) + total_tokens

    day = data['daily'].setdefault(date_key, {
        'runs': 0, 'words': 0, 'tokens': 0,
        'gemini_tokens': 0, 'openrouter_tokens': 0, 'ollama_tokens': 0,
    })
    day['runs'] += 1
    day['words'] += in_words
    day['tokens'] += total_tokens
    if mode in ('api', 'openrouter'):
        day['openrouter_tokens'] = int(day.get('openrouter_tokens', 0)) + total_tokens
    elif mode == 'gemini':
        day['gemini_tokens'] = int(day.get('gemini_tokens', 0)) + total_tokens
    elif mode in ('ollama', 'neural'):
        day['ollama_tokens'] = int(day.get('ollama_tokens', 0)) + total_tokens

    for word, inc in marker_items:
        data['markers'][word] = int(data['markers'].get(word, 0)) + int(inc or 1)

    log_row = {
        'timestamp': now.isoformat(timespec='seconds'),
        'date': date_key,
        'mode': mode,
        'preset': entry.get('preset') or 'practitioner',
        'model': entry.get('model') or '',
        'input_words': in_words,
        'output_words': out_words,
        'invisible_chars_removed': invis,
        'cliches_replaced': cliches,
        'score': entry.get('score', 0),
        'total_tokens': total_tokens,
        'markers': [w for w, _ in marker_items[:8]],
    }
    data['logs'].insert(0, log_row)
    data['logs'] = data['logs'][:100]
    _save_analytics(data)
    return data


class AntiwatermarkHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def _read_json_body(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length).decode('utf-8')
        try:
            return json.loads(body)
        except Exception:
            return {'text': body}

    def _send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))

    def _send_error_json(self, message, status=400):
        self._send_json({'error': message}, status)

    def do_POST(self):
        if self.path == '/api/clean':
            self._handle_clean()
        elif self.path == '/api/rewrite':
            self._handle_rewrite()
        elif self.path == '/api/analytics/log':
            self._handle_analytics_log()
        elif self.path == '/api/settings':
            self._handle_settings_save()
        elif self.path == '/api/presets':
            self._handle_presets_save()
        elif self.path == '/api/learning/feedback':
            self._handle_learning_feedback()
        elif self.path == '/api/learning/distill':
            self._handle_learning_distill()
        elif self.path == '/api/models/ping':
            self._handle_model_ping()
        elif self.path.startswith('/api/learning/') and self.path.endswith('/rollback'):
            self._handle_learning_rollback()
        elif self.path == '/api/jobs/start':
            self._handle_job_start()
        elif self.path.startswith('/api/jobs/') and self.path.endswith('/cancel'):
            self._handle_job_cancel()
        elif self.path.startswith('/api/jobs/') and self.path.endswith('/resume'):
            self._handle_job_resume()
        elif self.path.startswith('/api/jobs/') and self.path.endswith('/dismiss'):
            self._handle_job_dismiss()
        else:
            self.send_error(404, "Endpoint not found")

    def do_DELETE(self):
        if self.path == '/api/analytics':
            _save_analytics(_empty_analytics())
            self._send_json({'ok': True})
        elif self.path == '/api/history':
            _save_history([])
            self._send_json({'ok': True, 'count': 0})
        elif self.path.startswith('/api/history/'):
            item_id = self.path[len('/api/history/'):].strip()
            items = [it for it in _load_history() if str(it.get('id')) != item_id]
            _save_history(items)
            self._send_json({'ok': True, 'count': len(items)})
        elif self.path.startswith('/api/presets/'):
            pid = self.path[len('/api/presets/'):].strip()
            presets = _load_custom_presets()
            presets.pop(pid, None)
            _save_custom_presets(presets)
            self._send_json({'ok': True, 'presets': presets})
        elif self.path.startswith('/api/learning/'):
            pid = self.path[len('/api/learning/'):].strip().lower()
            _delete_preset_learning(pid)
            self._send_json({'ok': True, 'learning': _load_learning()})
        elif self.path == '/api/settings/key':
            cfg = _load_local_config()
            cfg['api_key'] = ''
            _save_local_config(cfg)
            self._send_json({'ok': True, 'has_key': False})
        elif self.path == '/api/settings/gemini-key':
            cfg = _load_local_config()
            cfg['gemini_api_key'] = ''
            _save_local_config(cfg)
            self._send_json({'ok': True, 'has_gemini_key': False})
        else:
            self.send_error(404, "Endpoint not found")

    def do_GET(self):
        if self.path == '/api/health':
            self._handle_health()
        elif self.path == '/api/config':
            self._handle_config()
        elif self.path == '/api/analytics':
            self._handle_analytics_get()
        elif self.path == '/api/history':
            items = _load_history()
            self._send_json({'storage': 'disk', 'file': 'data/history.json', 'items': items})
        elif self.path == '/api/presets':
            self._send_json({'storage': 'disk', 'file': 'data/presets.json', 'presets': _load_custom_presets()})
        elif self.path == '/api/learning':
            self._send_json({'storage': 'disk', 'file': 'data/learning.json', 'learning': _load_learning()})
        elif self.path == '/api/jobs/active':
            self._handle_job_active()
        elif self.path == '/api/settings':
            self._handle_settings_get()
        elif self.path == '/api/openrouter/key':
            self._handle_openrouter_key_status()
        elif self.path.startswith('/api/models/gemini'):
            self._handle_models_gemini()
        elif self.path.startswith('/api/models/openrouter'):
            self._handle_models_openrouter()
        else:
            super().do_GET()

    def _handle_presets_save(self):
        data = self._read_json_body()
        label = str(data.get('label') or '').strip()
        prompt = str(data.get('prompt') or '').strip()
        if not label or not prompt:
            self._send_error_json('Preset name and directive text are required.', 400)
            return
        raw_id = str(data.get('id') or '').strip().lower()
        pid = raw_id or ('custom_' + re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')[:32])
        presets = _load_custom_presets()
        presets[pid] = {'id': pid, 'label': label, 'prompt': prompt, 'custom': True}
        _save_custom_presets(presets)
        self._send_json({'ok': True, 'id': pid, 'presets': presets})

    def _handle_learning_feedback(self):
        data = self._read_json_body()
        prof = _record_learning_feedback(
            preset=data.get('preset') or 'practitioner',
            output_text=data.get('output_text') or '',
            action=(data.get('action') or 'copy').lower(),
            variation_index=int(data.get('variation_index') or 0),
            source_is_learned=bool(data.get('source_is_learned')),
            input_words=int(data.get('input_words') or 0),
            rejected_texts=data.get('rejected_texts') if isinstance(data.get('rejected_texts'), list) else None,
        )
        self._send_json({'ok': True, 'profile': prof, 'learning': _load_learning()})

    def _handle_learning_rollback(self):
        """POST /api/learning/<preset>/rollback — Restore previous Style DNA card version."""
        parts = self.path.strip('/').split('/')
        key = _safe_preset_key(parts[2] if len(parts) >= 4 else 'practitioner')
        prof = _load_preset_learning(key) or _load_learning().get(key)
        if not prof or not prof.get('dna_history'):
            self._send_error_json('No previous Style DNA version to roll back to.', 404)
            return
        prev = prof['dna_history'].pop()
        prof['dna_text'] = prev.get('dna_text', '')
        prof['dna_version'] = prev.get('dna_version', 0)
        prof['dna_est_tokens'] = prev.get('dna_est_tokens', 0)
        prof['distilled_at'] = prev.get('distilled_at', '')
        prof['distilled_sample_count'] = prev.get('distilled_sample_count', 0)
        _save_preset_learning(key, prof)
        self._send_json({'ok': True, 'profile': prof, 'learning': _load_learning()})

    def _handle_learning_distill(self):
        """POST /api/learning/distill — Offline TextGrad-style compiler: compress saved chosen/rejected pairs into a ~60-token Style DNA card."""
        data = self._read_json_body()
        key = _safe_preset_key(data.get('preset') or 'practitioner')
        prof = _load_preset_learning(key) or _load_learning().get(key)
        if not prof or int(prof.get('samples', 0)) < 1:
            self._send_error_json('Save at least 1 liked or copied variation for this preset first.', 400)
            return

        # Pick only the sharpest 6 contrastive pairs (or up to 6 chosen samples) to keep distill cost tiny
        pairs = (prof.get('pairs') or [])[:6]
        chosen = (prof.get('chosen') or [])[:6]
        stats_summary = (
            f"samples={prof.get('samples', 0)} | avg_sent={prof.get('avg_sentence_words', 0)}w "
            f"| std={prof.get('avg_burstiness', 0)} | short={prof.get('avg_short_pct', 0)}% "
            f"med={prof.get('avg_med_pct', 0)}% long={prof.get('avg_long_pct', 0)}% "
            f"| avg_word_len={prof.get('avg_word_len', 0)} | contractions={round(float(prof.get('avg_contraction_rate', 0))*100, 1)}% "
            f"| em_dash_free={round(float(prof.get('em_dash_free_rate', 1))*100)}%"
        )
        blocks = [f"LOCAL STATS ({key}): {stats_summary}"]
        if pairs:
            blocks.append("CONTRASTIVE PAIRS (CHOSEN vs SKIPPED):")
            for i, p in enumerate(pairs, 1):
                rej_one = (p.get('rejected') or [''])[0][:280]
                blocks.append(f"[{i}] CHOSEN: {p.get('chosen', '')[:320]}\n    SKIPPED: {rej_one}")
        else:
            blocks.append("CHOSEN SAMPLES:")
            for i, c in enumerate(chosen, 1):
                blocks.append(f"[{i}] {c.get('text', '')[:320]}")

        sys_prompt = (
            "You are a concise style-distillation compiler. Compare the user's local writing stats and "
            "CHOSEN vs SKIPPED outputs to extract ONLY the psychological writing pattern in under 75 words.\n"
            "Output EXACTLY 3 ultra-dense lines (NO intro, NO markdown, NO quotes from examples, NO facts):\n"
            "prefer: <short comma-separated phrasing, tone, opening, and vocabulary habits>\n"
            "avoid: <short comma-separated patterns consistently rejected/skipped>\n"
            "pacing: <one crisp rule for sentence rhythm & directness>"
        )
        user_msg = "\n\n".join(blocks)

        cfg = _load_local_config()
        provider = (data.get('provider') or '').lower()
        g_key = (data.get('api_key') if provider == 'gemini' else '') or cfg.get('gemini_api_key') or os.environ.get('GEMINI_API_KEY') or ''
        or_key = (data.get('api_key') if provider != 'gemini' else '') or cfg.get('api_key') or os.environ.get('OPENROUTER_API_KEY') or ''
        use_gemini = (provider == 'gemini' and bool(g_key)) or (not or_key and bool(g_key))

        dna_raw = ''
        used_tokens = 0
        used_model = ''
        try:
            if use_gemini:
                model = (data.get('model') if provider == 'gemini' else '') or cfg.get('gemini_model') or 'gemini-2.5-flash'
                model = model.removeprefix('models/').strip()
                payload = {
                    'systemInstruction': {'parts': [{'text': sys_prompt}]},
                    'contents': [{'role': 'user', 'parts': [{'text': user_msg}]}],
                    'generationConfig': {'temperature': 0.2, 'maxOutputTokens': 220},
                }
                urls = [f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"]
                if g_key.strip().startswith('AQ.'):
                    urls.append(f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:generateContent")
                resp_json = None
                for idx, ep in enumerate(urls):
                    req = urllib.request.Request(
                        ep,
                        data=json.dumps(payload).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'x-goog-api-key': g_key.strip()},
                        method='POST',
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=int(data.get('timeout') or 35)) as resp:
                            resp_json = json.loads(resp.read().decode('utf-8'))
                        break
                    except urllib.error.HTTPError as e:
                        if idx == 0 and len(urls) > 1 and e.code in (400, 401, 403):
                            continue
                        raise
                cands = (resp_json or {}).get('candidates') or []
                parts = ((cands[0].get('content') or {}).get('parts') or []) if cands else []
                dna_raw = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
                meta = (resp_json or {}).get('usageMetadata') or {}
                used_tokens = int(meta.get('totalTokenCount') or 0)
                used_model = f"gemini:{model}"
            elif or_key:
                base_url = (data.get('base_url') or cfg.get('base_url') or 'https://openrouter.ai/api/v1').strip().rstrip('/')
                ep = base_url if base_url.endswith('/chat/completions') else f"{base_url}/chat/completions"
                model = (data.get('model') if provider != 'gemini' else '') or cfg.get('model') or 'openrouter/free'
                payload = {
                    'model': model,
                    'messages': [
                        {'role': 'system', 'content': sys_prompt},
                        {'role': 'user', 'content': user_msg},
                    ],
                    'temperature': 0.2,
                    'max_tokens': 240,
                }
                if 'openrouter.ai' in base_url:
                    payload['reasoning'] = {'enabled': False}
                req = urllib.request.Request(
                    ep,
                    data=json.dumps(payload).encode('utf-8'),
                    headers={
                        'Content-Type': 'application/json',
                        'Authorization': f"Bearer {or_key.strip()}",
                        'HTTP-Referer': 'http://localhost:8000',
                        'X-Title': 'AntiHuman',
                    },
                    method='POST',
                )
                with urllib.request.urlopen(req, timeout=int(data.get('timeout') or 35)) as resp:
                    resp_json = json.loads(resp.read().decode('utf-8'))
                dna_raw = ((resp_json.get('choices') or [{}])[0].get('message', {}).get('content') or '').strip()
                used_tokens = int((resp_json.get('usage') or {}).get('total_tokens') or 0)
                used_model = resp_json.get('model') or model
            else:
                self._send_error_json('Add a Gemini or OpenRouter API key to distill your Style DNA.', 400)
                return
        except Exception as e:
            self._send_error_json(f"Distill failed: {e}", 502)
            return

        if not dna_raw:
            self._send_error_json('Model returned an empty Style DNA card. Try again.', 502)
            return

        # Keep max 3 compact lines (~<=90 tokens)
        clean_lines = [ln.strip() for ln in dna_raw.splitlines() if ln.strip()][:3]
        dna_text = '\n'.join(clean_lines)[:420]
        est_tokens = max(1, round(len(dna_text.split()) * 1.35))

        if (prof.get('dna_text') or '').strip():
            hist = prof.get('dna_history') or []
            hist.append({
                'dna_text': prof.get('dna_text', ''),
                'dna_version': prof.get('dna_version', 1),
                'dna_est_tokens': prof.get('dna_est_tokens', 0),
                'distilled_at': prof.get('distilled_at', ''),
                'distilled_sample_count': prof.get('distilled_sample_count', 0),
            })
            prof['dna_history'] = hist[-5:]

        prof['dna_text'] = dna_text
        prof['dna_version'] = int(prof.get('dna_version', 0)) + 1
        prof['dna_est_tokens'] = est_tokens
        prof['distilled_sample_count'] = int(prof.get('samples', 0))
        prof['distilled_at'] = datetime.datetime.now().isoformat(timespec='seconds')
        prof['distilled_model'] = used_model
        _save_preset_learning(key, prof)

        self._send_json({
            'ok': True,
            'profile': prof,
            'learning': _load_learning(),
            'distill_tokens': used_tokens,
            'dna_est_tokens': est_tokens,
            'model': used_model,
        })

    def _handle_settings_get(self):
        cfg = _load_local_config()
        key = (cfg.get('api_key') or os.environ.get('OPENROUTER_API_KEY') or '').strip()
        g_key = (cfg.get('gemini_api_key') or os.environ.get('GEMINI_API_KEY') or '').strip()
        self._send_json({
            'storage': 'disk',
            'file': 'data/config.json',
            'base_url': cfg.get('base_url') or 'https://openrouter.ai/api/v1',
            'model': cfg.get('model') or 'openrouter/free',
            'has_key': bool(key),
            'key_preview': _mask_key(key),
            'gemini_model': cfg.get('gemini_model') or 'gemini-2.5-flash',
            'has_gemini_key': bool(g_key),
            'gemini_key_preview': _mask_key(g_key),
        })

    def _handle_settings_save(self):
        data = self._read_json_body()
        cfg = _load_local_config()
        if 'base_url' in data and str(data['base_url']).strip():
            cfg['base_url'] = str(data['base_url']).strip().rstrip('/')
        if 'model' in data and str(data['model']).strip():
            cfg['model'] = str(data['model']).strip()
        if 'api_key' in data and str(data['api_key']).strip():
            cfg['api_key'] = str(data['api_key']).strip()
        if 'gemini_model' in data and str(data['gemini_model']).strip():
            cfg['gemini_model'] = str(data['gemini_model']).strip()
        if 'gemini_api_key' in data and str(data['gemini_api_key']).strip():
            cfg['gemini_api_key'] = str(data['gemini_api_key']).strip()
        _save_local_config(cfg)
        key = cfg.get('api_key') or ''
        g_key = cfg.get('gemini_api_key') or ''
        self._send_json({
            'ok': True,
            'storage': 'disk',
            'has_key': bool(key),
            'key_preview': _mask_key(key),
            'base_url': cfg.get('base_url') or 'https://openrouter.ai/api/v1',
            'model': cfg.get('model') or 'openrouter/free',
            'has_gemini_key': bool(g_key),
            'gemini_key_preview': _mask_key(g_key),
            'gemini_model': cfg.get('gemini_model') or 'gemini-2.5-flash',
        })

    def _handle_models_gemini(self):
        """GET /api/models/gemini — Fetch live available text models directly from Google Gemini."""
        cfg = _load_local_config()
        g_key = (cfg.get('gemini_api_key') or os.environ.get('GEMINI_API_KEY') or '').strip()
        if not g_key:
            self._send_json({'models': [], 'count': 0, 'error': 'Add a Gemini API key first to load live models.'})
            return
        urls = ['https://generativelanguage.googleapis.com/v1beta/models']
        if g_key.startswith('AQ.'):
            urls.append('https://aiplatform.googleapis.com/v1/publishers/google/models')
        skip_parts = (
            '-tts', '-image', 'imagen', 'veo', 'embedding', 'aqa', 'lyria',
            'audio', 'robotics', 'computer-use', 'deep-research',
            'nano-banana', 'transcribe', 'antigravity-preview',
        )
        for url in urls:
            try:
                req = urllib.request.Request(url, headers={'x-goog-api-key': g_key}, method='GET')
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                raw_list = data.get('models') or data.get('publisherModels') or []
                models = []
                for m in raw_list:
                    methods = m.get('supportedGenerationMethods')
                    if methods is not None and 'generateContent' not in methods:
                        continue
                    mid = (m.get('name') or '').removeprefix('models/').strip()
                    if not mid:
                        continue
                    low = mid.lower()
                    if any(sp in low for sp in skip_parts):
                        continue
                    models.append(mid)
                # Put verified fastest non-deprecated models at top, then Flash / Flash-Lite / Gemini / Gemma
                models = sorted(set(models), key=lambda x: (
                    0 if x == 'gemini-3.5-flash-lite' else
                    1 if x == 'gemini-3.5-flash' else
                    2 if x == 'gemini-3.1-flash-lite' else
                    3 if 'flash-lite' in x else
                    4 if 'flash' in x else
                    5 if 'gemini' in x else
                    6,
                    x
                ))
                self._send_json({'models': models, 'count': len(models), 'source': 'live', 'health': _get_model_health_map('gemini')})
                return
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 403) and len(urls) > 1 and url == urls[0]:
                    continue
                err = e.read().decode('utf-8', errors='ignore')[:160]
                self._send_json({'models': [], 'count': 0, 'error': f'HTTP {e.code}: {err}'}, 502)
                return
            except Exception as e:
                self._send_json({'models': [], 'count': 0, 'error': str(e)}, 502)
                return

    def _handle_models_openrouter(self):
        """GET /api/models/openrouter — Fetch live available models directly from OpenRouter."""
        show_all = 'all=1' in self.path
        try:
            req = urllib.request.Request('https://openrouter.ai/api/v1/models', method='GET')
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode('utf-8')).get('data') or []
            ids = [str(m.get('id') or '').strip() for m in data if m.get('id')]
            if show_all:
                free = sorted(m for m in ids if ':free' in m or m == 'openrouter/free')
                paid = sorted(m for m in ids if m not in free)
                models = (['openrouter/free'] + [m for m in free if m != 'openrouter/free']) + paid
            else:
                free = sorted(m for m in ids if ':free' in m)
                models = (['openrouter/free'] if 'openrouter/free' in ids else []) + free
            self._send_json({'models': models, 'count': len(models), 'total': len(ids), 'free_only': not show_all, 'source': 'live', 'health': _get_model_health_map('openrouter')})
        except Exception as e:
            self._send_json({'models': [], 'count': 0, 'error': str(e)}, 502)

    def _handle_model_ping(self):
        """POST /api/models/ping — Tiny 1-token availability check (NOT logged in data/analytics.json)."""
        data = self._read_json_body()
        provider = (data.get('provider') or 'gemini').lower()
        model = (data.get('model') or '').strip()
        if not model:
            self._send_error_json('Model ID is required.', 400)
            return
        cfg = _load_local_config()
        t0 = time.time()
        try:
            if provider == 'gemini':
                g_key = (data.get('api_key') or cfg.get('gemini_api_key') or os.environ.get('GEMINI_API_KEY') or '').strip()
                if not g_key:
                    self._send_error_json('No Gemini API key saved.', 400)
                    return
                model = model.removeprefix('models/').strip()
                payload = {
                    'contents': [{'role': 'user', 'parts': [{'text': '1'}]}],
                    'generationConfig': {'maxOutputTokens': 1},
                }
                urls = [f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"]
                if g_key.startswith('AQ.'):
                    urls.append(f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:generateContent")
                last_code, last_err = 502, ''
                for idx, url in enumerate(urls):
                    req = urllib.request.Request(
                        url,
                        data=json.dumps(payload).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'x-goog-api-key': g_key},
                        method='POST',
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=12) as resp:
                            resp.read()
                        ms = (time.time() - t0) * 1000
                        _record_model_health('gemini', model, 200, ms)
                        self._send_json({'ok': True, 'model': model, 'status': 'ok', 'code': 200, 'latency_ms': round(ms)})
                        return
                    except urllib.error.HTTPError as e:
                        last_code = e.code
                        last_err = e.read().decode('utf-8', errors='ignore')[:160]
                        if idx == 0 and len(urls) > 1 and e.code in (400, 401, 403):
                            continue
                        break
                ms = (time.time() - t0) * 1000
                _record_model_health('gemini', model, last_code, ms, last_err)
                self._send_json({'ok': False, 'model': model, 'status': _MODEL_HEALTH[f'gemini:{model}']['status'], 'code': last_code, 'latency_ms': round(ms), 'error': last_err})
                return
            else:
                or_key = (data.get('api_key') or cfg.get('api_key') or os.environ.get('OPENROUTER_API_KEY') or '').strip()
                base_url = (data.get('base_url') or cfg.get('base_url') or 'https://openrouter.ai/api/v1').strip().rstrip('/')
                ep = base_url if base_url.endswith('/chat/completions') else f"{base_url}/chat/completions"
                payload = {
                    'model': model,
                    'messages': [{'role': 'user', 'content': '1'}],
                    'max_tokens': 1,
                }
                if 'openrouter.ai' in base_url:
                    payload['reasoning'] = {'enabled': False}
                req = urllib.request.Request(
                    ep,
                    data=json.dumps(payload).encode('utf-8'),
                    headers={
                        'Content-Type': 'application/json',
                        'Authorization': f"Bearer {or_key}" if or_key else '',
                        'HTTP-Referer': 'http://localhost:8000',
                        'X-Title': 'AntiHuman',
                    },
                    method='POST',
                )
                try:
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        resp.read()
                    ms = (time.time() - t0) * 1000
                    _record_model_health('openrouter', model, 200, ms)
                    self._send_json({'ok': True, 'model': model, 'status': 'ok', 'code': 200, 'latency_ms': round(ms)})
                    return
                except urllib.error.HTTPError as e:
                    err = e.read().decode('utf-8', errors='ignore')[:160]
                    ms = (time.time() - t0) * 1000
                    _record_model_health('openrouter', model, e.code, ms, err)
                    self._send_json({'ok': False, 'model': model, 'status': _MODEL_HEALTH[f'openrouter:{model}']['status'], 'code': e.code, 'latency_ms': round(ms), 'error': err})
                    return
        except Exception as e:
            ms = (time.time() - t0) * 1000
            _record_model_health(provider, model, 504, ms, str(e))
            self._send_json({'ok': False, 'model': model, 'status': 'down', 'code': 504, 'latency_ms': round(ms), 'error': str(e)})

    def _handle_openrouter_key_status(self):
        cfg = _load_local_config()
        key = (cfg.get('api_key') or os.environ.get('OPENROUTER_API_KEY') or '').strip()
        if not key:
            self._send_error_json('No API key saved in data/config.json', 400)
            return
        req = urllib.request.Request(
            'https://openrouter.ai/api/v1/key',
            headers={'Authorization': f'Bearer {key}'},
            method='GET'
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read().decode('utf-8'))
            self._send_json(body)
        except Exception as e:
            self._send_error_json(f'Key check failed: {e}', 502)

    def _handle_analytics_get(self):
        data = _load_analytics()
        top_markers = sorted(data['markers'].items(), key=lambda kv: kv[1], reverse=True)[:15]
        today_key = datetime.date.today().isoformat()
        today_info = data['daily'].get(today_key, {})
        self._send_json({
            'storage': 'disk',
            'file': 'data/analytics.json',
            'totals': data['totals'],
            'daily': data['daily'],
            'today': {
                'date': today_key,
                'runs': int(today_info.get('runs', 0)),
                'words': int(today_info.get('words', 0)),
                'tokens': int(today_info.get('tokens', 0)),
                'gemini_tokens': int(today_info.get('gemini_tokens', 0)),
                'openrouter_tokens': int(today_info.get('openrouter_tokens', 0)),
                'ollama_tokens': int(today_info.get('ollama_tokens', 0)),
            },
            'top_markers': [{'word': w, 'count': c} for w, c in top_markers],
            'logs': data['logs'][:100],
            'active_days': len(data['daily']),
            'streak': _compute_streak(data['daily']),
        })

    def _handle_analytics_log(self):
        data = self._read_json_body()
        _record_analytics(data)
        self._send_json({'ok': True})

    def _handle_clean(self):
        """POST /api/clean — Fast Mode deterministic cleaning."""
        data = self._read_json_body()
        raw_text = data.get('text', '')
        humanize = data.get('humanize', True)

        start = time.time()
        _, pre_scorecard = clean_text(raw_text, humanize=False)
        cleaned, scorecard = clean_text(raw_text, humanize=humanize)
        duration_ms = round((time.time() - start) * 1000, 1)

        if raw_text.strip() and not data.get('skip_log'):
            _record_analytics({
                'mode': 'fast',
                'preset': data.get('domain') or 'fast',
                'input_words': len(raw_text.split()),
                'output_words': len(cleaned.split()),
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'score': scorecard.get('human_confidence_pct', 100.0),
                'total_tokens': 0,
                'markers': pre_scorecard.get('detected_markers', {}),
            })
            _record_history('fast', data.get('domain') or 'fast', '', 'normal', raw_text, cleaned, 0)

        self._send_json({
            'text': cleaned,
            'engine': 'builtin',
            'processing_time_ms': duration_ms,
            'validation_passed': True,
            'diagnostics': {
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'human_confidence_pct': scorecard.get('human_confidence_pct', 100.0),
                'pattern_risk_level': scorecard.get('pattern_risk_level', 'N/A'),
                'sentence_count': scorecard.get('sentence_count', 0),
                'total_words': scorecard.get('total_words', 0),
                'detected_markers': scorecard.get('detected_markers', {}),
            }
        })

    def _handle_rewrite(self):
        """POST /api/rewrite — Rewrite via local Ollama or opt-in OpenAI-compatible API."""
        data = self._read_json_body()
        raw_text = data.get('text', '')
        provider = (data.get('provider') or 'ollama').lower()
        model = (data.get('model') or '').strip() or ('llama3.2' if provider == 'ollama' else '')
        temperature = float(data.get('temperature', 0.95))
        timeout = float(data.get('timeout', 60.0))
        domain = data.get('domain', 'general')

        if not raw_text.strip():
            self._send_error_json("No text provided")
            return

        if provider == 'gemini':
            self._handle_gemini_rewrite(raw_text, data, model, temperature, timeout, domain)
            return

        if provider in ('custom', 'openai', 'openrouter'):
            self._handle_remote_rewrite(raw_text, data, model, temperature, timeout, domain)
            return

        config = RewriteConfig(
            temperature=temperature,
            max_tokens=4096,
            timeout_seconds=timeout,
            model=model,
            domain=domain
        )

        try:
            backend = OllamaBackend(model=model)

            if not backend.is_available():
                self._send_error_json(
                    "Ollama is not running. Start it with: ollama serve",
                    503
                )
                return

            start = time.time()
            rewritten = backend.rewrite(raw_text, config)
            duration_ms = round((time.time() - start) * 1000, 1)

            # Validate the output
            shield = ImmunityShield()
            shield.shield(raw_text)
            validation = validate_output(raw_text, rewritten, shield)

            if not validation.is_valid:
                # Fallback to deterministic cleaning
                cleaned, scorecard = clean_text(raw_text, humanize=True)
                self._send_json({
                    'text': cleaned,
                    'engine': backend.name(),
                    'processing_time_ms': duration_ms,
                    'validation_passed': False,
                    'validation_failures': validation.failures,
                    'rollback': True,
                    'diagnostics': {
                        'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                        'cliches_replaced': scorecard.get('cliches_replaced', 0),
                        'human_confidence_pct': scorecard.get('human_confidence_pct', 100.0),
                        'pattern_risk_level': scorecard.get('pattern_risk_level', 'N/A'),
                    }
                })
                return

            # Validated neural output (estimate local tokens — unlimited)
            _, scorecard = clean_text(rewritten, humanize=False)
            in_words = len(raw_text.split())
            out_words = len(rewritten.split())
            est_prompt = max(1, int(round(in_words * 1.33)))
            est_comp = max(1, int(round(out_words * 1.33)))
            est_total = est_prompt + est_comp
            _record_analytics({
                'mode': 'ollama',
                'preset': domain,
                'model': model,
                'input_words': in_words,
                'output_words': out_words,
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'score': scorecard.get('human_confidence_pct', 100.0),
                'total_tokens': est_total,
                'markers': scorecard.get('detected_markers', {}),
            })
            _record_history('ollama', domain, model, data.get('length') or 'normal', raw_text, rewritten, est_total)
            self._send_json({
                'text': rewritten,
                'engine': backend.name(),
                'processing_time_ms': duration_ms,
                'validation_passed': True,
                'usage': {
                    'prompt_tokens': est_prompt,
                    'completion_tokens': est_comp,
                    'total_tokens': est_total,
                    'estimated': True,
                    'unlimited': True,
                },
                'diagnostics': {
                    'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                    'cliches_replaced': scorecard.get('cliches_replaced', 0),
                    'human_confidence_pct': scorecard.get('human_confidence_pct', 100.0),
                    'pattern_risk_level': scorecard.get('pattern_risk_level', 'N/A'),
                    'sentence_count': scorecard.get('sentence_count', 0),
                    'total_words': scorecard.get('total_words', 0),
                    'detected_markers': scorecard.get('detected_markers', {}),
                }
            })

        except SecurityError as e:
            self._send_error_json(str(e), 403)
        except BackendError as e:
            self._send_error_json(f"Backend error: {e}", 502)
        except Exception as e:
            self._send_error_json(f"Unexpected error: {e}", 500)

    def _handle_gemini_rewrite(self, raw_text, data, model, temperature, timeout, domain):
        """Native Google Gemini API rewrite with strict system_instruction + automatic cleanup."""
        local_cfg = _load_local_config()
        api_key = (
            data.get('api_key')
            or local_cfg.get('gemini_api_key')
            or os.environ.get('GEMINI_API_KEY')
            or ''
        ).strip()
        if not api_key:
            self._send_error_json("No Gemini API key saved. Add one in the Gemini tab (aistudio.google.com/apikey).", 400)
            return

        model = (model or local_cfg.get('gemini_model') or 'gemini-2.5-flash').strip()
        if model.startswith('models/'):
            model = model[len('models/'):]

        shield = ImmunityShield()
        shielded = shield.shield(raw_text)

        length_mode = (data.get('length') or 'normal').lower()
        src_words = max(1, len(raw_text.split()))
        src_paras = max(1, len([p for p in raw_text.split('\n\n') if p.strip()]))
        if length_mode == 'concise':
            min_w = max(8, round(src_words * 0.50))
            max_w = max(min_w + 4, round(src_words * 0.70))
            length_instruction = (
                f"LENGTH TARGET (STRICT): Source has {src_words} words ({src_paras} paragraph(s)). "
                f"Output strictly between {min_w} and {max_w} words. Cut filler; keep all facts, numbers, URLs, and code."
            )
            max_tokens = min(8192, max(1024, round(max_w * 3.0)))
        elif length_mode == 'long':
            min_w = max(src_words + 15, round(src_words * 1.30))
            max_w = max(min_w + 15, round(src_words * 1.60))
            length_instruction = (
                f"LENGTH TARGET (HIGH PRIORITY): Source has {src_words} words ({src_paras} paragraph(s)). "
                f"Each variation MUST be longer than the source: strictly between {min_w} and {max_w} words. "
                f"Do NOT summarize or shrink it. Explain briefly why each point matters in plain practical detail (no invented numbers, URLs, or AI fluff)."
            )
            max_tokens = min(8192, max(1536, round(max_w * 3.0)))
        else:
            min_w = max(5, round(src_words * 0.90))
            max_w = max(min_w + 5, round(src_words * 1.10))
            length_instruction = (
                f"LENGTH TARGET (STRICT): Source has {src_words} words ({src_paras} paragraph(s)). "
                f"Output strictly between {min_w} and {max_w} words. Match roughly {src_paras} paragraph(s)."
            )
            max_tokens = min(8192, max(1024, round(max_w * 3.0)))

        use_learned = bool(data.get('use_learned'))
        num_vars = 1 if use_learned else max(1, min(4, int(data.get('variations') or 4)))
        learned_addon = _build_learned_addon(domain) if use_learned else ''
        var_addon = _variation_instruction(num_vars, domain)
        if num_vars > 1:
            max_tokens = min(8192, max(2048, round(max_tokens * 2.2)))

        custom_prompt = (data.get('custom_prompt') or '').strip()
        base_persona = custom_prompt if custom_prompt else CleanLLM.wrap_prompt('', domain=domain)
        system_text = (
            f"{base_persona}\n\n"
            f"{length_instruction}{learned_addon}{var_addon}\n\n"
            "STRICT RULES:\n"
            "1. Follow the style directive above strictly on every single sentence.\n"
            "2. Preserve all facts, numbers, citations, URLs, code blocks, HTML tags, and placeholders like ⟦AW-...⟧ verbatim.\n"
            "3. Return ONLY the rewritten text (with <<<AW_VAR_N>>> markers when generating multiple variations) — zero greetings or explanation.\n"
            f"4. Each variation MUST include ALL {src_paras} paragraph(s) of the input. Never place <<<AW_VAR_N>>> between paragraphs of the same rewrite."
        )

        ai_studio_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        vertex_express_url = f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:generateContent"
        payload = {
            'systemInstruction': {'parts': [{'text': system_text}]},
            'contents': [{'role': 'user', 'parts': [{'text': shielded}]}],
            'generationConfig': {
                'temperature': max(0.82, min(temperature, 0.92)) if num_vars > 1 else temperature,
                'topP': 0.92,
                'maxOutputTokens': max_tokens,
            },
        }
        headers = {
            'Content-Type': 'application/json',
            'x-goog-api-key': api_key,
        }
        # Support legacy AIza... keys AND new AQ.... auth keys (AI Studio + Vertex AI Express Mode fallback)
        endpoints = [ai_studio_url]
        if api_key.startswith('AQ.'):
            endpoints = [ai_studio_url, vertex_express_url]

        start = time.time()
        body = None
        last_err = None
        for idx, endpoint in enumerate(endpoints):
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode('utf-8'),
                headers=headers,
                method='POST',
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode('utf-8'))
                break
            except urllib.error.HTTPError as e:
                err_body = e.read().decode('utf-8', errors='ignore')[:300]
                last_err = (e.code, err_body, endpoint)
                # Retry against Vertex AI Express Mode if an AQ. key was rejected by AI Studio
                if idx == 0 and len(endpoints) > 1 and e.code in (400, 401, 403):
                    print(f"[Gemini] AI Studio returned HTTP {e.code} for AQ. key; retrying Vertex AI Express Mode…", flush=True)
                    continue
                _record_model_health('gemini', model, e.code, (time.time() - start) * 1000, err_body)
                print(f"[Gemini ERROR] HTTP {e.code} ({model}) @ {endpoint}: {err_body}", flush=True)
                self._send_error_json(f"Gemini API error {e.code}: {err_body}", 502)
                return
            except Exception as e:
                _record_model_health('gemini', model, 504, (time.time() - start) * 1000, str(e))
                print(f"[Gemini ERROR] ({model}) @ {endpoint}: {e}", flush=True)
                self._send_error_json(f"Gemini request failed: {e}", 502)
                return

        if body is None:
            code, err_body, ep = last_err or (502, 'Unknown error', ai_studio_url)
            self._send_error_json(f"Gemini API error {code}: {err_body}", 502)
            return

        candidates = body.get('candidates') or []
        parts = ((candidates[0].get('content') or {}).get('parts') or []) if candidates else []
        raw_out = ''.join(p.get('text', '') for p in parts if not p.get('thought'))
        if not raw_out.strip():
            self._send_error_json(f"Gemini ({model}) returned empty content.", 502)
            return

        duration_ms = round((time.time() - start) * 1000, 1)
        _record_model_health('gemini', model, 200, duration_ms)
        meta = body.get('usageMetadata') or {}
        prompt_tok = int(meta.get('promptTokenCount') or 0)
        comp_tok = int(meta.get('candidatesTokenCount') or 0)
        total_tok = int(meta.get('totalTokenCount') or (prompt_tok + comp_tok))

        raw_vars = _parse_variations(raw_out.strip(), expected=num_vars, source_words=src_words)
        _, pre_scorecard = clean_text(raw_text, humanize=False)
        cleaned_vars = []
        scorecard = {}
        for rv in raw_vars:
            rv = _strip_em_dashes(rv)
            unsh = shield.unshield(rv)
            unsh = _strip_spurious_backticks(raw_text, unsh)
            cv, sc = clean_text(unsh, humanize=False)
            cleaned_vars.append(cv)
            if not scorecard:
                scorecard = sc
        cleaned_vars, trunc_warning = _filter_complete_variations(cleaned_vars, src_words, length_mode)
        rewritten = cleaned_vars[0] if cleaned_vars else shield.unshield(raw_out.strip())
        if trunc_warning:
            scorecard = dict(scorecard or {})
            scorecard['truncated_warning'] = trunc_warning

        if not data.get('skip_log'):
            _record_analytics({
                'mode': 'gemini',
                'preset': domain,
                'model': model,
                'input_words': len(raw_text.split()),
                'output_words': len(rewritten.split()),
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'score': scorecard.get('human_confidence_pct', 100.0),
                'total_tokens': total_tok,
                'markers': pre_scorecard.get('detected_markers', {}),
            })
            _record_history('gemini', domain, model, length_mode, raw_text, rewritten, total_tok)

        self._send_json({
            'text': rewritten,
            'variations': cleaned_vars,
            'is_learned': use_learned,
            'engine': f"gemini ({model})",
            'processing_time_ms': duration_ms,
            'validation_passed': True,
            'usage': {
                'prompt_tokens': prompt_tok,
                'completion_tokens': comp_tok,
                'total_tokens': total_tok,
            },
            'diagnostics': {
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'human_confidence_pct': scorecard.get('human_confidence_pct', 100.0),
                'pattern_risk_level': scorecard.get('pattern_risk_level', 'N/A'),
                'sentence_count': scorecard.get('sentence_count', 0),
                'total_words': scorecard.get('total_words', 0),
                'detected_markers': scorecard.get('detected_markers', {}),
                'truncated_warning': scorecard.get('truncated_warning', ''),
            },
        })

    def _handle_remote_rewrite(self, raw_text, data, model, temperature, timeout, domain):
        """Opt-in OpenRouter / OpenAI-compatible rewrite."""
        local_cfg = _load_local_config()
        base_url = (data.get('base_url') or local_cfg.get('base_url') or 'https://openrouter.ai/api/v1').strip().rstrip('/')
        if not base_url.startswith(('http://', 'https://')):
            self._send_error_json("Base URL must start with http:// or https://", 400)
            return
        endpoint = base_url if base_url.endswith('/chat/completions') else f"{base_url}/chat/completions"

        api_key = (
            data.get('api_key')
            or local_cfg.get('api_key')
            or os.environ.get('OPENROUTER_API_KEY')
            or ''
        ).strip()
        model = (model or local_cfg.get('model') or 'openrouter/free').strip()

        shield = ImmunityShield()
        shielded = shield.shield(raw_text)
        length_mode = (data.get('length') or 'normal').lower()
        src_words = max(1, len(raw_text.split()))
        src_paras = max(1, len([p for p in raw_text.split('\n\n') if p.strip()]))
        if length_mode == 'concise':
            min_w = max(8, round(src_words * 0.50))
            max_w = max(min_w + 4, round(src_words * 0.70))
            max_tokens = min(4096, max(1024, round(max_w * 3.0)))
            length_instruction = (
                f'<length_constraint mode="concise">\n'
                f'- Source size: {src_words} words ({src_paras} paragraph(s)).\n'
                f'- REQUIRED output range: strictly between {min_w} and {max_w} words. Hard ceiling: {max_w} words.\n'
                f'- Cut filler, hedging, and redundant clauses while preserving facts, numbers, URLs, and code.\n'
                f'</length_constraint>'
            )
        elif length_mode == 'long':
            min_w = max(src_words + 15, round(src_words * 1.30))
            max_w = max(min_w + 15, round(src_words * 1.60))
            max_tokens = min(4096, max(1536, round(max_w * 3.0)))
            length_instruction = (
                f'<length_constraint mode="long">\n'
                f'- Source size: {src_words} words ({src_paras} paragraph(s)).\n'
                f'- REQUIRED output range: strictly between {min_w} and {max_w} words.\n'
                f'- Expand with clearer mechanics, cause-and-effect context, and practical detail. No invented facts or AI fluff.\n'
                f'</length_constraint>'
            )
        else:
            min_w = max(5, round(src_words * 0.90))
            max_w = max(min_w + 5, round(src_words * 1.10))
            max_tokens = min(4096, max(1024, round(max_w * 3.0)))
            length_instruction = (
                f'<length_constraint mode="normal">\n'
                f'- Source size: {src_words} words ({src_paras} paragraph(s)).\n'
                f'- REQUIRED output range: strictly between {min_w} and {max_w} words.\n'
                f'- Match roughly {src_paras} paragraph(s). Do NOT shorten, summarize, or pad.\n'
                f'</length_constraint>'
            )
        use_learned = bool(data.get('use_learned'))
        num_vars = 1 if use_learned else max(1, min(4, int(data.get('variations') or 4)))
        learned_addon = _build_learned_addon(domain) if use_learned else ''
        var_addon = _variation_instruction(num_vars, domain)
        if num_vars > 1:
            max_tokens = min(4096, max(2048, round(max_tokens * 2.2)))

        custom_prompt = (data.get('custom_prompt') or '').strip()
        base_persona = custom_prompt if custom_prompt else CleanLLM.wrap_prompt('', domain=domain)
        system_msg = (
            f"{base_persona}\n\n"
            f"{length_instruction}{learned_addon}{var_addon}\n\n"
            "Return ONLY the rewritten text (with <<<AW_VAR_N>>> markers when generating multiple variations). "
            f"Each variation MUST include ALL {src_paras} paragraph(s) of the input; never place <<<AW_VAR_N>>> between paragraphs of the same rewrite. "
            "Preserve code, math, URLs, HTML tags, and placeholders like ⟦AW-...⟧ verbatim."
        )

        payload = {
            'model': model,
            'messages': [
                {'role': 'system', 'content': system_msg},
                {'role': 'user', 'content': shielded},
            ],
            'temperature': max(0.85, min(temperature, 0.98)) if num_vars > 1 else temperature,
            'top_p': 0.95,
            'max_tokens': max_tokens,
        }
        if 'openrouter.ai' in base_url:
            payload['reasoning'] = {'enabled': False}

        headers = {
            'Content-Type': 'application/json',
            'HTTP-Referer': 'http://localhost:8000',
            'X-Title': 'AntiHuman',
        }
        if api_key:
            headers['Authorization'] = f"Bearer {api_key}"

        def _post_openrouter(body_payload):
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(body_payload).encode('utf-8'),
                headers=headers,
                method='POST'
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))

        start = time.time()
        try:
            try:
                body = _post_openrouter(payload)
            except urllib.error.HTTPError as e:
                err_body = e.read().decode('utf-8', errors='ignore')
                # Some free models mandate reasoning and reject reasoning.enabled=false with 400
                if e.code == 400 and 'reasoning' in err_body.lower() and 'reasoning' in payload:
                    payload.pop('reasoning', None)
                    payload['max_tokens'] = max(2048, payload.get('max_tokens', 1024))
                    body = _post_openrouter(payload)
                else:
                    raise urllib.error.HTTPError(e.url, e.code, e.msg, e.hdrs, fp=None) from RuntimeError(err_body[:300])
            msg = (body.get('choices') or [{}])[0].get('message') or {}
            raw_out = msg.get('content')
            if isinstance(raw_out, list):
                raw_out = ''.join(
                    part.get('text', '') if isinstance(part, dict) else str(part)
                    for part in raw_out
                )
            if not raw_out or not str(raw_out).strip():
                finish = (body.get('choices') or [{}])[0].get('finish_reason') or 'unknown'
                self._send_error_json(
                    f"Model '{model}' returned empty content (finish_reason={finish}). "
                    f"Reasoning models can exhaust tokens before answering — try a non-reasoning :free model.",
                    502
                )
                return
            raw_out = str(raw_out)
        except urllib.error.HTTPError as e:
            if e.__cause__ and isinstance(e.__cause__, RuntimeError):
                err_body = str(e.__cause__)
            else:
                err_body = e.read().decode('utf-8', errors='ignore')[:300]
            _record_model_health('openrouter', model, e.code, (time.time() - start) * 1000, err_body)
            print(f"[OpenRouter ERROR] HTTP {e.code} ({model}): {err_body}", flush=True)
            self._send_error_json(f"API error {e.code}: {err_body}", 502)
            return
        except Exception as e:
            _record_model_health('openrouter', model, 504, (time.time() - start) * 1000, str(e))
            print(f"[OpenRouter ERROR] ({model}): {e}", flush=True)
            self._send_error_json(f"API request failed: {e}", 502)
            return

        duration_ms = round((time.time() - start) * 1000, 1)
        _record_model_health('openrouter', body.get('model') or model, 200, duration_ms)
        if model != (body.get('model') or model):
            _record_model_health('openrouter', model, 200, duration_ms)
        usage = body.get('usage') or {}
        raw_vars = _parse_variations(raw_out, expected=num_vars, source_words=src_words)
        _, pre_scorecard = clean_text(raw_text, humanize=False)
        cleaned_vars = []
        scorecard = {}
        for rv in raw_vars:
            rv = _strip_em_dashes(rv)
            unsh = shield.unshield(rv)
            unsh = _strip_spurious_backticks(raw_text, unsh)
            cv, sc = clean_text(unsh, humanize=False)
            cleaned_vars.append(cv)
            if not scorecard:
                scorecard = sc
        cleaned_vars, trunc_warning = _filter_complete_variations(cleaned_vars, src_words, length_mode)
        rewritten = cleaned_vars[0] if cleaned_vars else shield.unshield(raw_out)
        if trunc_warning:
            scorecard = dict(scorecard or {})
            scorecard['truncated_warning'] = trunc_warning
        total_tok = int(usage.get('total_tokens') or (usage.get('prompt_tokens', 0) + usage.get('completion_tokens', 0)))
        routed_model = body.get('model') or model
        if not data.get('skip_log'):
            _record_analytics({
                'mode': 'openrouter',
                'preset': domain,
                'model': routed_model,
                'input_words': len(raw_text.split()),
                'output_words': len(rewritten.split()),
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'score': scorecard.get('human_confidence_pct', 100.0),
                'total_tokens': total_tok,
                'markers': pre_scorecard.get('detected_markers', {}),
            })
            _record_history('openrouter', domain, routed_model, length_mode, raw_text, rewritten, total_tok)

        self._send_json({
            'text': rewritten,
            'variations': cleaned_vars,
            'is_learned': use_learned,
            'engine': f"openrouter ({routed_model})",
            'processing_time_ms': duration_ms,
            'validation_passed': True,
            'usage': {
                'prompt_tokens': usage.get('prompt_tokens', 0),
                'completion_tokens': usage.get('completion_tokens', 0),
                'total_tokens': usage.get('total_tokens', 0),
            },
            'diagnostics': {
                'invisible_chars_removed': scorecard.get('invisible_chars_removed', 0),
                'cliches_replaced': scorecard.get('cliches_replaced', 0),
                'human_confidence_pct': scorecard.get('human_confidence_pct', 100.0),
                'pattern_risk_level': scorecard.get('pattern_risk_level', 'N/A'),
                'sentence_count': scorecard.get('sentence_count', 0),
                'total_words': scorecard.get('total_words', 0),
                'detected_markers': scorecard.get('detected_markers', {}),
                'truncated_warning': scorecard.get('truncated_warning', ''),
            }
        })

    def _handle_job_start(self):
        """POST /api/jobs/start — Start a persistent background rewrite job that survives refreshes."""
        global _JOB_MEM, _JOB_THREAD
        data = self._read_json_body()
        raw_text = (data.get('text') or '').strip()
        if not raw_text:
            self._send_error_json('Text is required to start a job.', 400)
            return
        provider = (data.get('provider') or 'custom').lower()
        mode_name = 'gemini' if provider == 'gemini' else 'openrouter'
        chunks = _split_chunks_server(raw_text, max_chars=6000)
        now_iso = datetime.datetime.now().isoformat(timespec='seconds')
        job_id = f"job_{int(time.time() * 1000)}"
        req_opts = {
            'provider': provider,
            'chunks': chunks,
            'start_idx': 0,
            'base_url': (data.get('base_url') or '').strip(),
            'api_key': (data.get('api_key') or '').strip(),
            'model': (data.get('model') or '').strip(),
            'temperature': float(data.get('temperature') if data.get('temperature') is not None else 0.85),
            'timeout': int(data.get('timeout') or 60),
            'domain': (data.get('domain') or 'general').strip(),
            'length': (data.get('length') or 'normal').lower(),
            'custom_prompt': (data.get('custom_prompt') or '').strip(),
            'use_learned': bool(data.get('use_learned')),
            'two_pass': bool(data.get('two_pass')),
            'variations': 1 if data.get('use_learned') else max(1, min(4, int(data.get('variations') or 4))),
        }

        cancel_ev = threading.Event()
        with _JOB_LOCK:
            # Cancel any previous running job cleanly with its own event
            for prev_ev in _JOB_EVENTS.values():
                prev_ev.set()
            _JOB_EVENTS.clear()
            _JOB_EVENTS[job_id] = cancel_ev
            _JOB_MEM = {
                'id': job_id,
                'status': 'running',
                'provider': provider,
                'mode': mode_name,
                'domain': req_opts['domain'],
                'length': req_opts['length'],
                'model': req_opts['model'],
                'routed_model': req_opts['model'],
                'total_chunks': len(chunks),
                'completed_chunks': 0,
                'current_chunk': 1,
                'input_text': raw_text,
                'chunks': chunks,
                'outputs': [],
                'variations': [],
                'is_learned': req_opts['use_learned'],
                'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
                'diagnostics': {},
                'error': '',
                'started_at': now_iso,
                'updated_at': now_iso,
                'started_ts': time.time(),
                # Store non-secret options for resume across server restarts
                'resume_opts': {k: v for k, v in req_opts.items() if k not in ('api_key', 'chunks')},
            }
            _save_active_job_disk(_JOB_MEM)
            snap = _public_job_snapshot(_JOB_MEM)

        _JOB_THREAD = threading.Thread(target=_job_worker, args=(job_id, req_opts, cancel_ev), daemon=True)
        _JOB_THREAD.start()
        self._send_json({'ok': True, 'job': snap}, 202)

    def _handle_job_active(self):
        """GET /api/jobs/active — Return current running/interrupted/error job (completed jobs live in History)."""
        global _JOB_MEM
        with _JOB_LOCK:
            if _JOB_MEM is not None:
                # Only return active/running/error/interrupted jobs (done jobs are already saved in History)
                if _JOB_MEM.get('status') in ('running', 'interrupted', 'error'):
                    self._send_json({'job': _public_job_snapshot(_JOB_MEM)})
                else:
                    self._send_json({'job': _public_job_snapshot(_JOB_MEM) if self.headers.get('X-Include-Done') == '1' else None})
                return
            disk = _load_active_job_disk()
            if disk and disk.get('status') in ('running', 'error', 'interrupted'):
                if disk.get('status') == 'running':
                    disk['status'] = 'interrupted'
                    _save_active_job_disk(disk)
                _JOB_MEM = disk
                self._send_json({'job': _public_job_snapshot(disk)})
                return
        self._send_json({'job': None})

    def _handle_job_cancel(self):
        """POST /api/jobs/<id>/cancel — Stop the active job and clear saved active_job.json."""
        global _JOB_MEM
        with _JOB_LOCK:
            for ev in _JOB_EVENTS.values():
                ev.set()
            _JOB_EVENTS.clear()
            if _JOB_MEM is not None:
                _JOB_MEM['status'] = 'cancelled'
                _JOB_MEM['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
            _clear_active_job_disk()
            _JOB_MEM = None
        self._send_json({'ok': True})

    def _handle_job_resume(self):
        """POST /api/jobs/<id>/resume — Resume remaining chunks of an interrupted/errored job."""
        global _JOB_MEM, _JOB_THREAD
        cancel_ev = threading.Event()
        with _JOB_LOCK:
            job = _JOB_MEM or _load_active_job_disk()
            if not job:
                self._send_error_json('No interrupted job found.', 404)
                return
            chunks = job.get('chunks') or _split_chunks_server(job.get('input_text') or '', max_chars=6000)
            outputs = job.get('outputs') or []
            start_idx = len(outputs)
            if start_idx >= len(chunks):
                _clear_active_job_disk()
                self._send_json({'ok': True, 'job': None})
                return
            ropts = dict(job.get('resume_opts') or {})
            req_opts = {
                'provider': job.get('provider') or 'custom',
                'chunks': chunks,
                'start_idx': start_idx,
                'base_url': ropts.get('base_url') or '',
                'api_key': '',
                'model': ropts.get('model') or job.get('model') or '',
                'temperature': float(ropts.get('temperature') if ropts.get('temperature') is not None else 0.85),
                'timeout': int(ropts.get('timeout') or 60),
                'domain': job.get('domain') or 'general',
                'length': job.get('length') or 'normal',
                'custom_prompt': ropts.get('custom_prompt') or '',
                'use_learned': bool(job.get('is_learned')),
                'variations': int(ropts.get('variations') or 4),
            }
            for prev_ev in _JOB_EVENTS.values():
                prev_ev.set()
            _JOB_EVENTS.clear()
            _JOB_EVENTS[job['id']] = cancel_ev
            job['status'] = 'running'
            job['error'] = ''
            job['current_chunk'] = start_idx + 1
            job['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
            _JOB_MEM = job
            _save_active_job_disk(_JOB_MEM)
            snap = _public_job_snapshot(_JOB_MEM)
            job_id = job['id']

        _JOB_THREAD = threading.Thread(target=_job_worker, args=(job_id, req_opts, cancel_ev), daemon=True)
        _JOB_THREAD.start()
        self._send_json({'ok': True, 'job': snap}, 202)

    def _handle_job_dismiss(self):
        """POST /api/jobs/<id>/dismiss — Clear disk record without cancelling if finished."""
        global _JOB_MEM
        with _JOB_LOCK:
            _clear_active_job_disk()
            if _JOB_MEM and _JOB_MEM.get('status') in ('done', 'error', 'interrupted', 'cancelled'):
                _JOB_MEM = None
        self._send_json({'ok': True})

    def _handle_health(self):
        """GET /api/health — Simple status check."""
        ollama_available = False
        model = 'llama3.2'
        try:
            backend = OllamaBackend(model=model)
            ollama_available = backend.is_available()
        except Exception:
            pass

        self._send_json({
            'local': True,
            'ollama': ollama_available,
            'model': model,
            'version': '2.0.0'
        })

    def _handle_config(self):
        """GET /api/config — Current configuration."""
        backends = get_available_backends()
        self._send_json({
            'version': '2.0.0',
            'local_only': True,
            'backends': [
                {'name': b.name(), 'available': b.is_available()}
                for b in backends
            ],
            'defaults': {
                'endpoint': 'http://127.0.0.1:11434',
                'model': 'llama3.2',
                'temperature': 0.7,
                'timeout': 60
            }
        })


def run_server(port=None):
    port = port or PORT
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    with http.server.ThreadingHTTPServer(("", port), AntiwatermarkHandler) as httpd:
        print("=" * 56, flush=True)
        print(f"  🛡️  AntiHuman v2.0 — Local Only", flush=True)
        print("=" * 56, flush=True)
        print(f"  🌐 Web UI:   http://localhost:{port}", flush=True)
        print(f"  📡 API:      http://localhost:{port}/api/clean", flush=True)
        print(f"  🔄 Rewrite:  http://localhost:{port}/api/rewrite", flush=True)
        print(f"  💚 Health:   http://localhost:{port}/api/health", flush=True)
        print(f"  ⚙️  Config:   http://localhost:{port}/api/config", flush=True)
        print(f"  🔒 Privacy:  100% local", flush=True)
        print("=" * 56, flush=True)
        print("  Press Ctrl+C to stop.\n", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n  🛑 Server stopped.", flush=True)


if __name__ == '__main__':
    run_server()
