"""Zero-dependency pure-Python feature extractors for MHRelink Micro-ML Suite.

Domains:
  1. Log Diagnoser   (192-dim): MHGUXX-Relink log.txt -> 12 diagnostic classes
  2. Addr Matcher    ( 64-dim): Recompiled C function body -> 32-dim L2 embedding
  3. Motion Anomaly  ( 64-dim): Monster/hunter motion & hitbox record -> 64-dim vector
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any

LOG_DIM = 192
ADDR_DIM = 64
MOTION_DIM = 64

LOG_CLASSES: list[dict[str, str]] = [
    {"id": "healthy", "zh": "运行正常", "hint": "日志未见致命错误，若功能未生效请检查模组启用开关或按键绑定。"},
    {"id": "missing_game_files", "zh": "缺少游戏文件或大小写不匹配", "hint": "检查 data/exefs 与 data/romfs 6 个核心启动文件及大小写（#644）。"},
    {"id": "gamelib_mismatch", "zh": "gamelib.id / gen.id 不匹配", "hint": "主程序与 mhgugame.so/.dll 版本不一致，请重新运行 make gen 或完整覆盖更新包。"},
    {"id": "hook_conflict_or_swallowed", "zh": "钩子冲突或被外层吞掉", "hint": "多个模组或外层宿主钩子挂接了同一地址，检查 fnhook_call_next 链式传递与加载顺序。"},
    {"id": "handshake_blocked", "zh": "V18 联机握手阻断", "hint": "检查 F1 握手诊断与 compatibility.json：补齐必填依赖或统一双方模组内容哈希。"},
    {"id": "abi_or_export_mismatch", "zh": "ABI 或宿主导出符号不匹配", "hint": "确认原生模组针对 V18 (1016B) / V17 (992B) 编译，且宿主包含全部 73 项导出符号。"},
    {"id": "utf8_or_manifest_error", "zh": "清单/路径 UTF-8 解析错误", "hint": "检查 mod.ini / compatibility.json 语法、UTF-8 无 BOM 编码及 mod_id 长度（<=48 字节）。"},
    {"id": "vulkan_or_shader_error", "zh": "Vulkan 驱动或着色器异常", "hint": "更新显卡驱动、清理 cache/ 着色器缓存，或暂时关闭 FSR/帧生成/DLSSNR 排查。"},
    {"id": "memory_or_guest_crash", "zh": "Guest 内存越界或段错误崩溃", "hint": "检查模组写入的 Guest 地址偏移（区分 MHGU 1.4.0 与 MHXX 1.5.1）及空指针判空。"},
    {"id": "net_ldn_or_port_error", "zh": "LDN 联机网络或端口冲突", "hint": "检查联邦服务器连通性、防火墙放行，或通过 MHGU_RM_HANDSHAKE_PORT 避开 47360 端口冲突。"},
    {"id": "cloud_or_save_error", "zh": "云存档鉴权或存档校验失败", "hint": "重新登录 Google Drive / WebDAV，检查网络代理与本地存档完整性。"},
    {"id": "audio_or_effects_error", "zh": "音频包或 Effekseer 特效加载失败", "hint": "确认是否使用 EFFEKSEER=1 构建、特效资源路径存在，及音频包清单格式正确。"},
]

# 96 curated signal regexes mined from MHGUXX-Relink runtime logs; remaining 96 dims are hashed token buckets.
_LOG_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        # 0..7: healthy / startup
        r"\[main\].*start|version\s+\d+\.\d+", r"\[rm\].*loaded\s+\d+\s+mod", r"\[vk\].*device|swapchain\s+ok",
        r"\[audio\].*init|opus|sdl\s+audio", r"\[net\].*ready|connected", r"\[hook\].*ok\b",
        r"all\s+checks\s+pass|0\s+errors", r"\[chat\].*sent",
        # 8..15: missing game files
        r"exefs|romfs", r"cannot\s+open|no\s+such\s+file|not\s+found|missing\s+file",
        r"case\s+mismatch|casing|main\.npdm|rtld|subsdk", r"putexefsromfs|game\s+files",
        r"start\s+check.*fail|black\s+screen", r"failed\s+to\s+open.*data/", r"romfs.*missing", r"exefs.*missing",
        # 16..23: gamelib mismatch
        r"gamelib\.id", r"gen\.id", r"mhgugame\.(so|dll)", r"make\s+gen",
        r"mismatch.*gamelib|gamelib.*mismatch", r"version\s+mismatch.*game", r"incompatible\s+game\s+lib", r"rebuild\s+game",
        # 24..31: hook conflict / swallowed
        r"fnhook", r"fnhook_call_original|fnhook_call_next", r"hook.*conflict|duplicate\s+hook|already\s+hooked",
        r"outer\s+hook|swallow|bypass", r"0x008c02a4|depart.*hook|counter-support", r"hook\s+table\s+full|MAX_HOOKS",
        r"\[hook\].*fail|\[hook\].*warn", r"detour.*overwrite",
        # 32..39: handshake blocked
        r"\[handshake\]|handshake_gate|RMHS_", r"RMHS_BLOCK|Quest\s+(Depart|Join)\s+Blocked",
        r"RMHS_DEGRADE|Mod\s+Handshake\s+Warning", r"same_id_diff_content|missing.*dep|required\s+mod",
        r"self_blocked|self-block", r"format_unsupported", r"incompatible\s+mod|peer.*missing", r"compatibility\.json",
        # 40..47: abi / export mismatch
        r"RmHostApi|api_version|abi\s+v?1[378]", r"undefined\s+symbol|unresolved\s+external|dlsym|GetProcAddress",
        r"rm_native_|rm_ui_bind|rm_mod_ready", r"host\s+export|check_host_symbols",
        r"struct\s+size|size\s+mismatch|992|1016", r"dlopen.*fail|LoadLibrary.*fail", r"wasm.*import|iwasm", r"unsupported\s+abi",
        # 48..55: utf8 / manifest error
        r"mod\.ini", r"invalid\s+mod_id|mod_id.*too\s+long|48\s+byte", r"utf-?8|invalid\s+encoding|mojibake",
        r"parse\s+error|json\s+error|syntax\s+error", r"manifest.*invalid|\[mod\]", r"environment.*guard|unsupported\s+env",
        r"unresolved.*ref|identity\.unresolved", r"schema.*version",
        # 56..63: vulkan / shader
        r"VK_ERROR_|VkResult", r"DEVICE_LOST|OUT_OF_DEVICE_MEMORY", r"shader|spir-?v|shaderc|pipeline",
        r"swapchain.*fail|vkCreate|vkQueueSubmit", r"sgsr2|fsr3|dlssnr|framegen", r"validation\s+layer|VUID-",
        r"vulkan.*init\s+fail|no\s+vulkan", r"gpu\s+hang|driver\s+recovery",
        # 64..71: memory / guest crash
        r"SIGSEGV|SIGABRT|SIGBUS|ACCESS_VIOLATION|0xc0000005", r"segfault|segmentation\s+fault",
        r"null\s+pointer|dereference|0x00000000", r"out\s+of\s+bounds|guest.*fault|G2H",
        r"stack\s+overflow|unmapped\s+addr", r"unhandled\s+exception|crash\s+dump", r"pc=0x|lr=0x|r13=0x", r"illegal\s+instruction",
        # 72..79: net / ldn / port
        r"\[ldn\]|ryuldn|ryusrv|vsock", r"47360|HANDSHAKE_PORT|port.*in\s+use|EADDRINUSE",
        r"timeout|timed\s+out|ETIMEDOUT", r"connection\s+refused|ECONNREFUSED|unreachable",
        r"enet|room.*fail|join.*fail", r"F_AUX|0xF0|udp.*fail", r"federation|hub\.mekcck", r"socket.*error",
        # 80..87: cloud / save
        r"\[cloud\]|webdav|gdrive|google\s+drive", r"401|403|unauthorized|invalid_grant|token\s+expired",
        r"oauth|pkce|refresh_token|drive\.file", r"checksum\s+mismatch|sha-?256.*mismatch|verify\s+fail",
        r"save.*corrupt|system_data|3ds.*convert", r"upload.*fail|download.*fail", r"quota\s+exceeded|429", r"mhgu_cloud",
        # 88..95: audio / effects
        r"\[effects\]|effekseer|efk", r"effects\s+disabled|EFFEKSEER=0", r"\[audio\]|audio_pack|bgm|sound\s+bank",
        r"opus.*fail|wav.*fail|decode\s+fail", r"owner_bridge|effect\s+handle", r"missing\s+efk|efkefc",
        r"WARN|WARNING", r"ERROR|FATAL|FAIL",
    ]
]
assert len(_LOG_PATTERNS) == 96


def extract_log_features(text: str) -> list[float]:
    """Extract 192-dim normalized feature vector from raw log.txt text."""
    vec = [0.0] * LOG_DIM
    lines = text.splitlines()
    n_lines = max(len(lines), 1)
    # 0..95: curated signal hits (log1p-scaled)
    for idx, pat in enumerate(_LOG_PATTERNS):
        hits = len(pat.findall(text))
        if hits:
            vec[idx] = min(math.log1p(hits) / 1.5, 1.5)
    # 96..183: hashed token buckets (88 dims)
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_.:/-]{2,31}|0x[0-9a-fA-F]{4,8}", text.lower())
    for tok in tokens[:4000]:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "little")
        bucket = 96 + (h % 88)
        vec[bucket] += 1.0
    max_b = max(vec[96:184]) if any(vec[96:184]) else 1.0
    for i in range(96, 184):
        if vec[i]:
            vec[i] = (math.log1p(vec[i]) / math.log1p(max_b)) * 0.35
    # 184..191: structural summary stats
    err_lines = sum(1 for ln in lines if "error" in ln.lower() or "fail" in ln.lower() or "fatal" in ln.lower())
    warn_lines = sum(1 for ln in lines if "warn" in ln.lower())
    hex_cnt = len(re.findall(r"0x[0-9a-fA-F]{6,8}", text))
    vec[184] = min(math.log1p(n_lines) / 10.0, 1.0)
    vec[185] = min(err_lines / n_lines * 5.0, 1.0)
    vec[186] = min(warn_lines / n_lines * 5.0, 1.0)
    vec[187] = min(math.log1p(err_lines) / 5.0, 1.0)
    vec[188] = min(math.log1p(hex_cnt) / 8.0, 1.0)
    vec[189] = 1.0 if err_lines == 0 and warn_lines <= 2 else 0.0
    vec[190] = 1.0 if any("[" in ln and "]" in ln for ln in lines[:20]) else 0.0
    vec[191] = min(len(text) / 50000.0, 1.0)
    return vec


# ---- Domain 2: Recompiled Function Structural Fingerprinter (64-dim)

_FUNC_OP_REGEXES: list[re.Pattern[str]] = [
    re.compile(p)
    for p in [
        r"\bLD32\b", r"\bLD16\b", r"\bLD16S\b", r"\bLD8\b", r"\bLD8S\b",
        r"\bST32\b", r"\bST16\b", r"\bST8\b",
        r"\bguest_call\b|\bf_[0-9a-fA-F]{6,8}\(", r"\bCOND_EQ\b|\bCOND_NE\b",
        r"\bCOND_LT\b|\bCOND_LE\b|\bCOND_GT\b|\bCOND_GE\b",
        r"\bCOND_CC\b|\bCOND_CS\b|\bCOND_LS\b|\bCOND_HI\b",
        r"\bgoto\s+L_", r"\breturn\b", r"\bswitch\s*\(",
        r"\bL_[0-9a-fA-F]+:", r"\bneon_|\bv[0-9]+\b|\bF32\b|\bF64\b",
        r"\bfloat\b|\bdouble\b", r"<<|>>", r"\&\s*0x|\|\s*0x|\^",
        r"\bMUL\b|\*", r"\/|%", r"\+\s*0x|\-\s*0x", r"c->r\[13\]",
        r"c->r\[14\]", r"c->r\[15\]", r"c->n\b|c->z\b|c->c\b|c->v\b",
        r"\bG2H\b", r"\bFN_ENTER\b", r"\bbr_dispatch\b",
        r"0x[0-9a-fA-F]{6,8}u?", r"\b0x[0-9a-fA-F]{1,3}u?\b",
    ]
]
assert len(_FUNC_OP_REGEXES) == 32


def extract_func_features(c_code: str) -> list[float]:
    """Extract 64-dim structural fingerprint from a recompiled C function body."""
    vec = [0.0] * ADDR_DIM
    lines = c_code.splitlines()
    n_lines = max(len(lines), 1)
    # 0..31: op-family densities (log-scaled relative to function size)
    for i, pat in enumerate(_FUNC_OP_REGEXES):
        cnt = len(pat.findall(c_code))
        if cnt:
            vec[i] = math.log1p(cnt) / math.log1p(n_lines + 4.0)
    # 32..47: register usage histogram r[0]..r[15]
    reg_counts = [0] * 16
    for m in re.finditer(r"c->r\[(\d+)\]", c_code):
        r = int(m.group(1))
        if 0 <= r < 16:
            reg_counts[r] += 1
    tot_r = sum(reg_counts) + 1.0
    for r in range(16):
        vec[32 + r] = reg_counts[r] / tot_r * 4.0
    # 48..55: hashed struct-offset fingerprint (offsets 0x04..0x3fff survive MHGU 1.4.0 <-> MHXX 1.5.1!)
    off_buckets = [0] * 8
    for m in re.finditer(r"[+-]\s*0x([0-9a-fA-F]{1,4})u?\b", c_code):
        val = int(m.group(1), 16)
        if 4 <= val <= 0x3FFF:
            h = (val * 2654435761) >> 29
            off_buckets[h & 7] += 1
    tot_off = sum(off_buckets) + 1.0
    for b in range(8):
        vec[48 + b] = math.log1p(off_buckets[b]) / math.log1p(tot_off) * 2.5
    # 56..63: global shape statistics (size, statement density, call/load/store ratios)
    loads = vec[0] + vec[1] + vec[2] + vec[3] + vec[4]
    stores = vec[5] + vec[6] + vec[7]
    branches = vec[9] + vec[10] + vec[11] + vec[12]
    calls = vec[8]
    vec[56] = min(math.log1p(n_lines) / 8.0, 1.0)
    vec[57] = min(math.log1p(len(c_code)) / 12.0, 1.0)
    vec[58] = loads / (loads + stores + 1e-4)
    vec[59] = stores / (loads + stores + 1e-4)
    vec[60] = min(branches / 3.0, 1.0)
    vec[61] = min(calls / 2.0, 1.0)
    vec[62] = min(c_code.count(";") / (n_lines * 4.0 + 1.0), 1.0)
    vec[63] = min(c_code.count("{") / (n_lines + 1.0), 1.0)
    return vec


# ---- Domain 3: Motion / Hitbox / Attack Anomaly Features (64-dim)

MOTION_FEATURE_NAMES: list[str] = [
    "duration_frames", "fps_scale", "root_dx", "root_dy", "root_dz",
    "root_speed_max", "root_accel_max", "yaw_rate_max", "pitch_rate_max", "roll_rate_max",
    "active_start_ratio", "active_end_ratio", "cancel_window_ratio", "recovery_ratio", "startup_ratio",
    "hitbox_count", "hitbox_radius_max", "hitbox_radius_min", "hitbox_offset_y", "hitbox_offset_z",
    "motion_value", "element_value", "status_value", "stun_value", "exhaust_value",
    "partbreak_mult", "sharpness_cost", "hitstop_frames", "knockback_tier", "guard_level",
    "super_armor_ratio", "iframe_ratio", "tracking_deg_per_frame", "gravity_scale", "airborne_ratio",
    "sound_cue_count", "vfx_cue_count", "bone_count_active", "max_bone_rot_deg", "max_bone_trans",
    "loop_flag", "blend_in_frames", "blend_out_frames", "stamina_cost", "hp_cost",
    "multi_hit_count", "hit_interval_frames", "camera_shake_amp", "haptic_amp", "projectile_speed",
    "projectile_count", "projectile_lifetime", "aggro_mult", "enrage_speed_mult", "fatigue_speed_mult",
    "size_scale", "collider_radius", "collider_height", "turn_clamp_deg", "interp_jerk_max",
    "nan_or_inf_flag", "neg_duration_flag", "overlap_window_flag", "reserved_checksum_norm",
]
assert len(MOTION_FEATURE_NAMES) == MOTION_DIM

# Reference normal ranges (mean, std) for MHGU/MHXX motion & hitbox records.
MOTION_NORM_STATS: list[tuple[float, float]] = [
    (48.0, 22.0), (1.0, 0.2), (0.0, 40.0), (0.0, 15.0), (80.0, 60.0),
    (12.0, 6.0), (4.0, 2.5), (4.5, 3.0), (1.5, 1.2), (1.0, 1.0),
    (0.28, 0.12), (0.58, 0.15), (0.78, 0.12), (0.35, 0.14), (0.25, 0.12),
    (2.0, 1.2), (120.0, 65.0), (45.0, 25.0), (90.0, 50.0), (110.0, 70.0),
    (42.0, 24.0), (15.0, 12.0), (10.0, 10.0), (12.0, 12.0), (8.0, 8.0),
    (1.05, 0.25), (1.0, 0.5), (4.0, 2.5), (2.0, 1.0), (1.0, 0.8),
    (0.20, 0.20), (0.05, 0.08), (2.5, 1.8), (1.0, 0.15), (0.10, 0.18),
    (2.0, 1.2), (2.0, 1.5), (28.0, 10.0), (22.0, 12.0), (8.0, 5.0),
    (0.1, 0.3), (5.0, 2.5), (6.0, 3.0), (15.0, 12.0), (0.0, 2.0),
    (1.3, 0.8), (6.0, 3.0), (0.35, 0.25), (0.3, 0.2), (18.0, 12.0),
    (0.4, 0.8), (45.0, 25.0), (1.0, 0.2), (1.15, 0.1), (0.85, 0.08),
    (1.0, 0.15), (110.0, 45.0), (180.0, 60.0), (6.0, 3.0), (2.0, 1.2),
    (0.0, 0.05), (0.0, 0.05), (0.0, 0.05), (0.5, 0.25),
]
assert len(MOTION_NORM_STATS) == MOTION_DIM


def extract_motion_features(rec: dict[str, Any]) -> list[float]:
    """Normalize a motion/hitbox JSON dict into a bounded 64-dim vector."""
    vec = [0.0] * MOTION_DIM
    has_nan = False
    for i, name in enumerate(MOTION_FEATURE_NAMES):
        mean, std = MOTION_NORM_STATS[i]
        raw = rec.get(name, mean)
        try:
            v = float(raw)
        except (TypeError, ValueError):
            v = mean
        if not math.isfinite(v):
            has_nan = True
            v = mean + 10.0 * std
        z = (v - mean) / (std + 1e-6)
        vec[i] = math.tanh(z / 3.0)
    if has_nan:
        vec[60] = 1.0
    if float(rec.get("duration_frames", 1.0)) <= 0.0:
        vec[61] = 1.0
    if float(rec.get("active_start_ratio", 0.2)) > float(rec.get("active_end_ratio", 0.6)):
        vec[62] = 1.0
    return vec
