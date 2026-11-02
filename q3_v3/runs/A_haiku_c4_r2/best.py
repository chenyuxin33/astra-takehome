def encode(img):
    import math
    
    max_v = max(img) if img else 0.0
    threshold = max(0.19, max_v * 0.30)
    
    sx = sy = sxx = syy = sxy = m = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > threshold:
                sx += v * j
                sy += v * i
                sxx += v * j * j
                syy += v * i * i
                sxy += v * j * i
                m += v
    
    if m < 0.05:
        return [8.0, 8.0, 2.5, 1.5, 0.0, 0.75]
    
    cx = sx / m
    cy = sy / m
    
    vxx = sxx / m - cx * cx
    vyy = syy / m - cy * cy
    vxy = sxy / m - cx * cy
    
    trace = vxx + vyy
    det = vxx * vyy - vxy * vxy
    disc = max(0, trace * trace - 4 * det)
    l1 = (trace + math.sqrt(disc)) / 2
    l2 = (trace - math.sqrt(disc)) / 2
    
    a = math.sqrt(max(l1, 0.1)) * 1.56
    b = math.sqrt(max(l2, 0.1)) * 1.56
    a = max(a, 0.5)
    b = max(b, 0.5)
    
    if abs(vxy) > 1e-6:
        th = 0.5 * math.atan2(2 * vxy, vxx - vyy)
    else:
        th = 0.0
    
    bright_vals = sorted([img[i*16+j] for i in range(16) for j in range(16) if img[i*16+j] > threshold])
    if bright_vals:
        idx_75 = min(len(bright_vals) - 1, int(len(bright_vals) * 0.75))
        max_bright = bright_vals[-1]
        amp = 0.75 * max_bright + 0.25 * bright_vals[idx_75]
    else:
        amp = max_v
    amp = max(0.60, min(1.0, amp))
    
    return [cx, cy, a, b, th, amp]

def decode(z):
    import math
    cx, cy, a, b, th, amp = z
    ct, st = math.cos(th), math.sin(th)
    img = []
    for i in range(16):
        for j in range(16):
            dx = j - cx
            dy = i - cy
            u = dx * ct + dy * st
            v = -dx * st + dy * ct
            rho = ((u / max(a, 0.1)) ** 2 + (v / max(b, 0.1)) ** 2) ** 0.5
            p = 0.5 * (1.0 - math.tanh(2.42 * (rho - 1.0)))
            img.append(amp * p)
    return img
