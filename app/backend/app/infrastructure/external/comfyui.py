"""
ComfyUI 适配器。未配置状态显式暴露；本地占位渲染器严格隔离并标注
为 PLACEHOLDER（不是真正的 ComfyUI 生成）。
"""
import struct
import zlib

import httpx

from app.core.config import get_settings


def _png_bytes(width: int, height: int, seed: int) -> bytes:
    """确定性渐变 PNG，确保生成的占位图是真实且合法的文件。"""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            r = (x * 255 // width + seed) % 256
            g = (y * 255 // height + seed * 3) % 256
            b = ((x + y) * 255 // (width + height) + seed * 7) % 256
            raw += bytes((r, g, b))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


class ComfyUIClient:
    def __init__(self):
        s = get_settings()
        self.base_url = s.COMFYUI_BASE_URL
        self.enabled = s.COMFYUI_ENABLED
        self.is_configured = False
        if self.enabled:
            try:
                r = httpx.get(f"{self.base_url}/system_stats", timeout=2.0)
                self.is_configured = r.status_code == 200
            except Exception:
                self.is_configured = False

    def status(self) -> dict:
        return {
            "provider": "comfyui",
            "base_url": self.base_url,
            "enabled": self.enabled,
            "is_configured": self.is_configured,
            "message": "ComfyUI 已连接" if self.is_configured else "ComfyUI 未配置/不可达，图片生成将使用本地占位渲染（PLACEHOLDER）",
        }

    def generate_video(self, prompt: str, workflow: dict | None = None, width: int = 512,
                       height: int = 512, seed: int = 42,
                       duration_seconds: int = 5) -> dict:
        """
        视频生成（ComfyUI）。

        **没有占位降级**：图像可以退化成明确标注的占位图，视频不行 ——
        放一段假视频进素材库比明确失败更糟。所以：

        * ComfyUI 未连通 → 明确失败，不产出任何字节；
        * ComfyUI 已连通但工作流没有视频输出节点 → 明确失败并说明原因。
        """
        if not self.is_configured:
            return {"success": False, "mode": "COMFYUI", "error": "COMFYUI_NOT_CONFIGURED",
                    "notice": "ComfyUI 未配置/不可达，视频生成不提供占位降级（避免假视频污染素材库）。"}
        workflow = workflow or {}
        if not workflow:
            return {"success": False, "mode": "COMFYUI", "error": "VIDEO_WORKFLOW_EMPTY",
                    "notice": "视频工作流为空，无法提交生成任务。"}
        try:
            resp = httpx.post(f"{self.base_url}/prompt", json={"prompt": workflow}, timeout=30.0)
            resp.raise_for_status()
        except Exception as exc:            # noqa: BLE001 —— 任何网络错误都视为失败
            return {"success": False, "mode": "COMFYUI", "error": f"COMFYUI_REQUEST_FAILED: {exc}",
                    "notice": "提交 ComfyUI 任务失败，未产生任何素材。"}
        payload = resp.json()
        prompt_id = (payload or {}).get("prompt_id")
        if not prompt_id:
            return {"success": False, "mode": "COMFYUI", "error": "COMFYUI_NO_PROMPT_ID",
                    "notice": "ComfyUI 未返回 prompt_id，无法取回视频，未产生任何素材。"}
        video = self._fetch_video(prompt_id)
        if video is None:
            return {"success": False, "mode": "COMFYUI", "error": "VIDEO_OUTPUT_UNAVAILABLE",
                    "notice": "ComfyUI 任务已提交，但没有取到视频输出，未产生任何素材。"}
        return {"success": True, "mode": "COMFYUI", "provider": "comfyui",
                "video_bytes": video, "width": width, "height": height, "seed": seed,
                "duration_seconds": duration_seconds, "prompt_id": prompt_id,
                "notice": "视频由 ComfyUI 实际生成。生成成功不等于已发布，也不等于合规通过。"}

    def _fetch_video(self, prompt_id: str) -> bytes | None:
        """从 ComfyUI 历史记录里取视频输出字节；取不到返回 None（不伪造）。"""
        try:
            resp = httpx.get(f"{self.base_url}/history/{prompt_id}", timeout=15.0)
            resp.raise_for_status()
            history = resp.json() or {}
        except Exception:
            return None
        entry = history.get(prompt_id) or {}
        for output in (entry.get("outputs") or {}).values():
            for node_output in output.get("videos", []) or output.get("gifs", []) or []:
                filename = node_output.get("filename")
                subfolder = node_output.get("subfolder") or ""
                folder = node_output.get("type") or "output"
                if not filename:
                    continue
                url = f"{self.base_url}/view"
                try:
                    data = httpx.get(url, params={"filename": filename, "subfolder": subfolder,
                                                  "type": folder}, timeout=30.0)
                    data.raise_for_status()
                    return data.content
                except Exception:
                    continue
        return None

    def generate(self, prompt: str, workflow: dict | None = None, width: int = 512, height: int = 512,
                 seed: int = 42) -> dict:
        if not self.is_configured:
            return {
                "success": True,
                "mode": "PLACEHOLDER",
                "image_bytes": _png_bytes(width, height, seed),
                "width": width, "height": height, "seed": seed,
                "provider": "local_placeholder",
                "notice": "ComfyUI 未配置，本次为本地占位图（PLACEHOLDER），不是真实 AI 生图结果",
            }
        # 真实 ComfyUI 调用路径（需要一份合法的、能映射提示词节点的 workflow JSON）
        workflow = workflow or {}
        resp = httpx.post(f"{self.base_url}/prompt", json={"prompt": workflow}, timeout=10.0)
        resp.raise_for_status()
        return {"success": False, "mode": "COMFYUI",
                "error": "ComfyUI 工作流已提交但结果下载未实现（需要 workflow 节点映射配置）",
                "notice": "未返回图片，不伪造生成结果"}
