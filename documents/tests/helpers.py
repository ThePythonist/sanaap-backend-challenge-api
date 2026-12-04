from io import BytesIO

from PIL import Image


def png_bytes(size=(2, 2)):
    image = Image.new("RGB", size, color="navy")
    result = BytesIO()
    image.save(result, format="PNG")
    return result.getvalue()
