import qrcode
import io
from django.core.files.base import ContentFile
from django.conf import settings


def generate_memory_qr_code(memory, request):
    """
    Generate QR code for a memory that contains a link to view the memory in web format
    """
    # Create the web memory URL (user-friendly display)
    memory_url = request.build_absolute_uri(f'/api/memories/web/{memory.id}/')
    
    # Create QR code instance
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    
    # Add data to QR code
    qr.add_data(memory_url)
    qr.make(fit=True)
    
    # Create QR code image
    qr_image = qr.make_image(fill_color="black", back_color="white")
    
    # Save to BytesIO buffer
    buffer = io.BytesIO()
    qr_image.save(buffer, format='PNG')
    buffer.seek(0)
    
    # Create Django file
    filename = f'memory_{memory.id}_qr.png'
    qr_file = ContentFile(buffer.getvalue(), name=filename)
    
    return qr_file
