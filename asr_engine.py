"""
语音识别模块 (ASR Engine)
==========================
功能：
  1. 通过麦克风录音，支持静音检测（VAD）自动停止。
  2. 调用 Google 在线接口或本地 Whisper 模型将语音转为文字。

依赖：pyaudio, speech_recognition, 可选 openai-whisper
"""

import base64
import concurrent.futures
import hashlib
import hmac
import json
import logging
import os
import struct
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from typing import Optional

from dotenv import load_dotenv
import pyaudio
import requests
import speech_recognition as sr

# ---- 加载 .env 环境变量（确保阿里云凭据等在函数调用前已就绪）----
load_dotenv()

# ---- 日志配置 ----
logger = logging.getLogger(__name__)

# ---- Token 缓存 ----
# 阿里云 NLS Token 有效期约 1 小时，这里缓存 50 分钟（留 10 分钟安全余量）
# 避免每次语音识别都重新请求 Token，减少网络开销和 API 调用次数
_token_cache: dict[str, str | float] = {"token": "", "expires_at": 0.0}
TOKEN_CACHE_TTL: int = 50 * 60  # 缓存时长：50 分钟（单位：秒）

# ---- 录音参数（采样率 / 声道 / 缓冲区大小）----
SAMPLE_RATE: int = 16000       # 16kHz 采样率，语音识别的标准值
CHANNELS: int = 1              # 单声道
CHUNK: int = 1024              # 每次从麦克风读取的音频帧数
FORMAT: int = pyaudio.paInt16  # 16 位整数量化


def record_audio(
    duration: Optional[float] = None,
    energy_threshold: int = 300,
    silence_duration: float = 1.5,
) -> bytes:
    """
    通过麦克风录音，支持静音检测自动停止。

    参数:
        duration:         固定录音时长（秒）。为 None 时启用静音检测自动停止。
        energy_threshold: RMS 能量阈值，低于此值视为静音。默认 300。
        silence_duration: 连续静音多少秒后自动停止。默认 1.5 秒。

    返回:
        bytes: 原始音频字节数据（PCM 16bit 单声道）。
    """
    logger.info(
        "开始录音：采样率=%d, 能量阈值=%d, 静音时长=%.1fs, 固定时长=%s",
        SAMPLE_RATE,
        energy_threshold,
        silence_duration,
        duration,
    )

    # ---- 步骤 1：初始化 PyAudio ----
    audio_interface = pyaudio.PyAudio()
    stream = audio_interface.open(
        format=FORMAT,
        channels=CHANNELS,
        rate=SAMPLE_RATE,
        input=True,                # 打开麦克风输入
        frames_per_buffer=CHUNK,
    )

    frames: list[bytes] = []                        # 存放每一块音频数据
    silent_chunks: int = 0                          # 连续静音块计数
    # 每秒音频被切分为 (采样率 / 块大小) 个块
    chunks_per_second: float = SAMPLE_RATE / CHUNK
    silent_limit: int = int(silence_duration * chunks_per_second)  # 静音块数上限

    logger.debug("每秒产生 %.1f 个音频块，静音上限 = %d 块", chunks_per_second, silent_limit)

    start_time = time.time()

    # ---- 步骤 2：循环读取音频数据 ----
    try:
        while True:
            # 从麦克风读取一块数据
            data: bytes = stream.read(CHUNK, exception_on_overflow=False)
            frames.append(data)

            # ---- 步骤 3：静音检测（VAD）----
            # 16bit PCM 每个采样 = 2 字节（小端序有符号整数）
            # 用 struct.unpack 正确解析，每 2 字节 → 1 个采样值（范围 -32768 ~ 32767）
            sample_count: int = len(data) // 2
            if sample_count > 0:
                samples = struct.unpack(f"<{sample_count}h", data)
                # 计算 RMS（均方根），衡量音量大小
                rms: float = (
                    sum(s ** 2 for s in samples) / sample_count
                ) ** 0.5
            else:
                rms = 0.0

            if rms < energy_threshold:
                silent_chunks += 1      # 音量太小 → 静音计数 +1
            else:
                silent_chunks = 0       # 有人说话 → 清零

            # ---- 步骤 4：判断是否该停止 ----
            elapsed = time.time() - start_time
            if duration is not None:
                # 固定时长模式：时间到了就停
                if elapsed >= duration:
                    logger.info("固定录音时长 %.1f 秒已到，停止录音。", duration)
                    break
            else:
                # 静音检测模式：连续静音超过上限就停
                if silent_chunks >= silent_limit:
                    logger.info("检测到连续静音 %.1f 秒，自动停止录音。", silence_duration)
                    break

    finally:
        # ---- 步骤 5：无论正常还是异常，都要关闭流 ----
        stream.stop_stream()
        stream.close()
        audio_interface.terminate()

    # ---- 步骤 6：拼接所有音频块并返回 ----
    audio_bytes: bytes = b"".join(frames)
    logger.info("录音结束，共 %d 字节（%.1f 秒）", len(audio_bytes), len(audio_bytes) / (SAMPLE_RATE * 2))
    return audio_bytes


def check_audio_quality(audio_bytes: bytes, min_rms: int = 100) -> bool:
    """
    检查录音质量是否合格（音量不能太低）。

    参数:
        audio_bytes: 原始 PCM 音频字节（16bit, 16000Hz, 单声道）。
        min_rms:     最低 RMS 阈值，低于此值认为录音无效。默认 100。

    返回:
        bool: True 表示音频质量合格，False 表示音量过低。
    """
    sample_count: int = len(audio_bytes) // 2
    if sample_count == 0:
        return False

    samples = struct.unpack(f"<{sample_count}h", audio_bytes)
    rms: float = (sum(s ** 2 for s in samples) / sample_count) ** 0.5

    logger.info("音频质量检查：RMS = %.1f，阈值 = %d", rms, min_rms)
    return rms >= min_rms


def _get_aliyun_token() -> str:
    """
    获取阿里云 NLS 服务临时 Token（使用标准 POP 签名，带缓存）。

    返回:
        str: 临时访问令牌（Token ID）。

    异常:
        ValueError: 缺少环境变量时抛出。
        RuntimeError: API 调用失败时抛出。
    """
    # ---- 步骤 0：先检查缓存 ----
    # 如果缓存中有 Token 且还没过期，直接复用，省掉一次网络请求
    current_time: float = time.time()
    cached_token = _token_cache["token"]
    cached_expires = _token_cache["expires_at"]
    if cached_token and current_time < float(cached_expires):
        remaining: float = float(cached_expires) - current_time
        logger.debug("Token 缓存命中，还剩 %.0f 秒，跳过重新获取", remaining)
        return str(cached_token)

    # ---- 步骤 1：读取凭据 ----
    logger.info("Token 缓存未命中或已过期，重新获取...")
    access_key_id: str | None = os.getenv("ALIYUN_ACCESS_KEY_ID")
    access_key_secret: str | None = os.getenv("ALIYUN_ACCESS_KEY_SECRET")

    if not access_key_id or not access_key_secret:
        raise ValueError("缺少阿里云凭据：请设置 ALIYUN_ACCESS_KEY_ID 和 ALIYUN_ACCESS_KEY_SECRET 环境变量")

    # ---- 构建请求参数 ----
    nonce: str = uuid.uuid4().hex
    timestamp: str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 查询参数（按字母序排序，用于签名和 URL）
    query_params: list[tuple[str, str]] = sorted([
        ("AccessKeyId", access_key_id),
        ("Action", "CreateToken"),
        ("Format", "JSON"),
        ("SignatureMethod", "HMAC-SHA1"),
        ("SignatureNonce", nonce),
        ("SignatureVersion", "1.0"),
        ("Timestamp", timestamp),
        ("Version", "2019-02-28"),
    ])
    query_string: str = urllib.parse.urlencode(query_params)

    # ---- 阿里云 POP 签名字符串：HTTPMethod&%2F&urlencode(参数) ----
    string_to_sign: str = "GET&" + urllib.parse.quote("/", safe="") + "&" + urllib.parse.quote(query_string, safe="")

    # HMAC-SHA1 签名，密钥后加 "&"
    signature: str = base64.b64encode(
        hmac.new(
            (access_key_secret + "&").encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1,
        ).digest()
    ).decode("utf-8")

    # ---- 拼接完整 URL ----
    token_url: str = (
        "https://nls-meta.cn-shanghai.aliyuncs.com/pop/2018-05-18/tokens?"
        + query_string
        + "&Signature=" + urllib.parse.quote(signature, safe="")
    )

    # ---- 发送请求（带重试）----
    last_exception: Exception | None = None
    token_data: dict = {}
    for attempt in range(3):  # 最多尝试 3 次
        try:
            resp = requests.get(token_url, timeout=10)
            resp.raise_for_status()
            token_data = resp.json()
            break  # 成功，跳出重试循环
        except requests.RequestException as e:
            last_exception = e
            if attempt < 2:
                delay: float = 2 ** attempt  # 指数退避：1s → 2s
                logger.warning("获取 Token 网络失败（第 %d/3 次）：%s，%.0f 秒后重试", attempt + 1, e, delay)
                time.sleep(delay)
        except (ValueError, KeyError) as e:
            logger.exception("获取阿里云 Token 响应解析失败")
            raise RuntimeError(f"获取 Token 响应异常：{e}") from e
    else:
        # 重试耗尽
        logger.exception("获取 Token 失败，已用完所有重试次数")
        raise RuntimeError(f"获取 Token 失败（已重试 3 次）：{last_exception}") from last_exception

    # ---- 步骤 6：提取 Token 并存入缓存 ----
    # 从响应中取出 Token ID
    nls_token: str | None = token_data.get("Token", {}).get("Id")
    if not nls_token:
        raise RuntimeError(f"Token 响应中缺少 Id：{token_data}")

    # 阿里云 Token 响应中 ExpireTime 字段表示过期秒数（通常 3600 = 1 小时）
    # 取（API 返回的过期时间）和（我们设定的缓存 TTL）的较小值，确保安全
    expires_in: int = token_data.get("Token", {}).get("ExpireTime", 3600)
    cache_ttl: float = min(float(expires_in), float(TOKEN_CACHE_TTL))
    _token_cache["token"] = nls_token
    _token_cache["expires_at"] = current_time + cache_ttl

    logger.info("阿里云 Token 获取成功，已缓存 %.0f 秒", cache_ttl)
    return nls_token


def _http_post_with_retry(
    url: str,
    data: bytes,
    headers: dict[str, str],
    timeout: int = 30,
    max_retries: int = 3,
) -> requests.Response:
    """
    发送 POST 请求，带指数退避重试。

    参数:
        url:         请求地址
        data:        请求体（原始字节）
        headers:     请求头
        timeout:     单次请求超时秒数
        max_retries: 最大重试次数（不含首次请求），总共最多尝试 1 + max_retries 次

    返回:
        requests.Response: 成功的响应对象

    异常:
        requests.RequestException: 所有重试均失败时抛出最后一次的异常
    """
    last_exception: Exception | None = None

    for attempt in range(max_retries + 1):  # 总共 1 次原始请求 + max_retries 次重试
        try:
            resp = requests.post(url, data=data, headers=headers, timeout=timeout)
            # 只有 5xx 服务端错误才值得重试，4xx 客户端错误（如参数错误）重试没意义
            if resp.status_code < 500:
                return resp
            # 5xx 错误：不抛异常，进入下面的重试逻辑
            logger.warning("服务端返回 %d，准备重试...（第 %d/%d 次）", resp.status_code, attempt + 1, max_retries + 1)
            last_exception = requests.HTTPError(f"服务端错误 {resp.status_code}: {resp.text[:200]}", response=resp)
        except (requests.ConnectionError, requests.Timeout) as e:
            # 网络层错误（连接失败、超时）：可以重试
            logger.warning("网络请求失败：%s，准备重试...（第 %d/%d 次）", e, attempt + 1, max_retries + 1)
            last_exception = e
        except requests.RequestException as e:
            # 其他请求异常（如 SSL 错误、重定向过多）：不重试，直接抛
            logger.exception("不可重试的请求异常")
            raise

        # 如果不是最后一次尝试，等待一段时间再重试
        if attempt < max_retries:
            delay: float = 2 ** attempt  # 指数退避：1s → 2s → 4s
            logger.info("等待 %.0f 秒后重试...", delay)
            time.sleep(delay)

    # 所有重试都失败了
    assert last_exception is not None
    raise last_exception


def aliyun_flash_recognizer(audio_bytes: bytes) -> str:
    """
    调用阿里云一句话识别（FlashRecognizer）API，将音频转为文字。
    先获取临时 Token，再用 Token 鉴权调用识别接口。

    参数:
        audio_bytes: 原始 PCM 音频字节（16bit, 16000Hz, 单声道）。

    返回:
        str: 识别出的文字。

    异常:
        ValueError: 缺少必要的环境变量时抛出。
        RuntimeError: API 调用失败时抛出。
    """
    # ---- 步骤 1：读取环境变量 ----
    appkey: str | None = os.getenv("ALIYUN_APPKEY")
    if not appkey:
        raise ValueError("缺少阿里云 Appkey：请设置 ALIYUN_APPKEY 环境变量")

    logger.info("开始阿里云一句话识别，音频大小 = %d 字节", len(audio_bytes))

    # ---- 步骤 2：获取 Token ----
    token: str = _get_aliyun_token()

    # ---- 步骤 3：拼接请求 URL（参数通过 query string 传递）----
    params: dict[str, str] = {
        "appkey": appkey,
        "format": "pcm",
        "sample_rate": "16000",
        "enable_punctuation_prediction": "true",
        "enable_inverse_text_normalization": "true",
    }
    query: str = urllib.parse.urlencode(params)
    url: str = f"https://nls-gateway-cn-shanghai.aliyuncs.com/stream/v1/asr?{query}"

    # ---- 步骤 4：发送 POST 请求（带指数退避重试，最多重试 2 次）----
    # 网络偶尔抖动很正常，重试可以大幅提高成功率
    try:
        resp = _http_post_with_retry(
            url,
            data=audio_bytes,  # 原始 PCM 字节，非 base64 非 JSON
            headers={
                "X-NLS-Token": token,
                "Content-type": "application/octet-stream",
            },
            timeout=30,
            max_retries=2,  # 最多重试 2 次（总共 3 次尝试）
        )
        # _http_post_with_retry 保证返回的 resp 状态码 < 500
        resp.raise_for_status()  # 如果还有 4xx 错误，这里会抛出
        result: dict = resp.json()
    except requests.RequestException as e:
        logger.exception("阿里云一句话识别网络请求失败（已重试）")
        raise RuntimeError(f"一句话识别请求失败：{e}") from e

    # ---- 步骤 5：解析返回结果 ----
    # 成功状态码为 20000000
    status_code: int = result.get("status", -1)
    if status_code == 20000000:
        text: str = result.get("result", "")
        logger.info("阿里云识别成功：%s", text)
        return text
    else:
        err_msg = f"阿里云识别失败：status={status_code}, message={result.get('message', '未知')}"
        logger.error(err_msg)
        raise RuntimeError(err_msg)


def _run_with_timeout(func, timeout: float, *args, **kwargs):
    """
    在独立线程中执行函数，超时则强制终止。

    参数:
        func:    要执行的函数
        timeout: 超时秒数
        *args, **kwargs: 传递给 func 的参数

    返回:
        func 的返回值

    异常:
        TimeoutError: 执行超过 timeout 秒
    """
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(func, *args, **kwargs)
        return future.result(timeout=timeout)


def transcribe(audio_data: bytes, engine: str = "google") -> str:
    """
    将音频字节数据转为文字。

    参数:
        audio_data: 原始 PCM 音频字节（16bit, 16000Hz, 单声道）。
        engine:     识别引擎。
                     - "google":  使用 Google Speech Recognition（免费，需联网）。
                     - "whisper": 使用本地 OpenAI Whisper 模型（离线，首次需下载）。

    返回:
        str: 识别出的文字；识别失败时返回错误提示字符串。
    """
    logger.info("开始语音识别，引擎 = %s", engine)

    # ---- 步骤 1：构造 speech_recognition 的 AudioData 对象 ----
    recognizer = sr.Recognizer()
    # sr.AudioData 需要原始字节 + 采样率 + 采样位宽
    sr_audio = sr.AudioData(audio_data, SAMPLE_RATE, 2)

    # 各引擎的超时时间
    ASR_TIMEOUT: dict[str, int] = {
        "google": 10,   # Google 国内无梯子会卡死，10 秒没回就放弃
        "whisper": 60,  # 本地模型首次加载慢，给充足时间
        "aliyun": 30,   # 阿里云接口本身有 timeout=30
    }

    try:
        if engine == "google":
            # ---- 步骤 2a：Google 在线识别（带超时保护）----
            # recognize_google 底层没有超时机制，GFW 环境下请求会永久挂起
            # 用线程池 + future.result(timeout) 强制超时
            logger.info("Google 识别启动，超时 = %d 秒", ASR_TIMEOUT["google"])
            text: str = _run_with_timeout(
                recognizer.recognize_google,
                ASR_TIMEOUT["google"],
                sr_audio,
                language="zh-CN",
            )
            logger.info("Google 识别成功：%s", text)
            return text

        elif engine == "whisper":
            # ---- 步骤 2b：本地 Whisper 识别（带超时保护）----
            # 首次运行会自动下载模型（约 140MB），用镜像加速
            if "HF_ENDPOINT" not in os.environ:
                os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                logger.info("已设置 HF_ENDPOINT 镜像以加速模型下载")

            logger.info("Whisper 识别启动，超时 = %d 秒", ASR_TIMEOUT["whisper"])
            text = _run_with_timeout(
                recognizer.recognize_whisper,
                ASR_TIMEOUT["whisper"],
                sr_audio,
                model="base",
                language="zh",
            )
            logger.info("Whisper 识别成功：%s", text)
            return text

        elif engine == "aliyun":
            # ---- 步骤 2c：阿里云一句话识别 ----
            # 国内可用，需在 .env 中设置 ALIYUN_ACCESS_KEY_ID / ALIYUN_ACCESS_KEY_SECRET / ALIYUN_APPKEY
            return aliyun_flash_recognizer(audio_data)

        else:
            err_msg = f"不支持的识别引擎：{engine}，请使用 'google'、'whisper' 或 'aliyun'。"
            logger.error(err_msg)
            return f"[错误] {err_msg}"

    except sr.UnknownValueError:
        # 语音识别没听清 / 无法理解
        err_msg = "未能识别出任何文字，请确保音量适中、吐字清晰。"
        logger.warning(err_msg)
        return f"[未识别] {err_msg}"

    except sr.RequestError as e:
        # 网络问题或服务端错误
        err_msg = f"语音识别服务请求失败：{e}"
        logger.error(err_msg)
        return f"[网络错误] {err_msg}"

    except concurrent.futures.TimeoutError:
        # Google 识别超时（国内 GFW 环境常见）
        err_msg = "语音识别超时，请尝试切换为「阿里云」引擎后重试。"
        logger.warning(err_msg)
        return f"[超时] {err_msg}"

    except Exception as e:
        # 其他异常（如阿里云 RuntimeError、ValueError 等）
        err_msg = f"语音识别失败：{e}"
        logger.exception(err_msg)
        return f"[错误] {err_msg}"
