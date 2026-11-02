def encode(img):
    import math
    
    sx = sy = m = 0.0
    max_val = max(img)
    threshold = max(0.30, max_val * 0.32)
    
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > threshold:
                sx += v * j
                sy += v * i
                m += v
    
    if m < 0.1:
        return [8.0, 8.0, 3.0, 2.0, 0.0, 0.8]
    
    cx, cy = sx / m, sy / m
    amp = max_val
    
    uxx = uyy = uxy = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > threshold:
                dx = j - cx
                dy = i - cy
                uxx += v * dx * dx
                uyy += v * dy * dy
                uxy += v * dx * dy
    
    uxx /= m
    uyy /= m
    uxy /= m
    
    trace = uxx + uyy
    det = uxx * uyy - uxy * uxy
    discriminant = max(0, trace * trace * 0.25 - det)
    lambda1 = trace * 0.5 + math.sqrt(discriminant)
    lambda2 = trace * 0.5 - math.sqrt(discriminant)
    
    a = max(1.0, math.sqrt(max(lambda1, 0.05)) * 2.0)
    b = max(0.5, math.sqrt(max(lambda2, 0.01)) * 2.0)
    
    if abs(uxy) > 1e-6:
        th = 0.5 * math.atan2(2 * uxy, uxx - uyy)
    else:
        th = 0.0
    
    return [cx, cy, a, b, th, amp]

def decode(z):
    import math
    cx, cy, a, b, th, amp = z
    ct, st = math.cos(th), math.sin(th)
    img = []
    
    # Adaptive fade width based on ellipse size and shape
    avg_axis = (a + b) / 2.0
    fade_width = 0.95 + 0.15 * (b / a)  # Wider fade for more eccentric ellipses
    
    for i in range(16):
        for j in range(16):
            dx = j - cx
            dy = i - cy
            u = dx * ct + dy * st
            v = -dx * st + dy * ct
            rho = ((u / a) ** 2 + (v / b) ** 2) ** 0.5
            
            # Smooth sigmoid-like transition over ~1 pixel
            # Center the transition around rho=1 with width controlled by fade_width
            p = (1.0 - rho) * fade_width + 0.40
            
            # Smooth sigmoid clipping instead of hard clipping
            # This reduces discontinuities in gradients
            if p > 1.0:
                val = 1.0
            elif p < 0.0:
                val = 0.0
            else:
                # Smooth interpolation using cubic Hermite
                val = p * p * (3.0 - 2.0 * p)
            
            img.append(amp * val)
    
    return img
