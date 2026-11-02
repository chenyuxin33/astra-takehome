def encode(img):
    import math
    
    sx = sy = sxx = syy = sxy = m = 0.0
    bright_vals = []
    
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.25:
                sx += v * j
                sy += v * i
                m += v
                bright_vals.append(v)
    
    if m == 0.0:
        return [8.0, 8.0, 2.5, 1.8, 0.0, 0.75]
    
    cx = sx / m
    cy = sy / m
    
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.25:
                dx = j - cx
                dy = i - cy
                sxx += v * dx * dx
                syy += v * dy * dy
                sxy += v * dx * dy
    
    sxx /= m
    syy /= m
    sxy /= m
    
    trace = sxx + syy
    det = sxx * syy - sxy * sxy
    disc = max(0.0, trace * trace / 4.0 - det)
    lam1 = trace / 2.0 + disc ** 0.5
    lam2 = trace / 2.0 - disc ** 0.5
    
    a = max(0.8, (lam1 ** 0.5) * 2.12)
    b = max(0.8, (lam2 ** 0.5) * 2.12)
    
    if abs(sxy) > 1e-6:
        th = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
    else:
        th = 0.0
    
    bright_vals.sort()
    med_idx = len(bright_vals) // 2
    amp = bright_vals[med_idx] if bright_vals else 0.75
    amp = min(1.0, max(0.55, amp))
    
    return [cx, cy, a, b, th, amp]

def decode(z):
    import math
    cx, cy, a, b, th, amp = z
    ct, st = math.cos(th), math.sin(th)
    img = []
    geom_mean = (a * b) ** 0.5
    fade_width = geom_mean * 0.80 + 0.42
    
    for i in range(16):
        for j in range(16):
            dx = j - cx
            dy = i - cy
            u = dx * ct + dy * st
            v = -dx * st + dy * ct
            rho = ((u / a) ** 2 + (v / b) ** 2) ** 0.5
            p = (1.0 - rho) * fade_width
            val = max(0.0, min(1.0, p))
            img.append(amp * val)
    return img
