from io import BytesIO

from PIL import Image


def png() -> bytes:
    """生成可实际解码的小图片供上传测试使用。"""
    output = BytesIO()
    Image.new('RGB', (16, 12), 'green').save(output, format='PNG')
    return output.getvalue()
