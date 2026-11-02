def encode(img):
    import math
    
    sx = sy = sxx = syy = sxy = m = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.2:
                sx += v * j
                sy += v * i
                sxx += v * j * j
                syy += v * i * i
                sxy += v * j * i
                m += v
    
    if m < 0.01:
        return [8.0, 8.0, 3.0, 2.0, 0.0, 0.8]
    
    cx = sx / m
    cy = sy / m
    
    cxx = sxx / m - cx * cx
    cyy = syy / m - cy * cy
    cxy = sxy / m - cx * cy
    
    trace = cxx + cyy
    det = cxx * cyy - cxy * cxy
    disc = trace * trace / 4.0 - det
    if disc < 0:
        disc = 0
    
    lam1 = trace / 2.0 + math.sqrt(disc)
    lam2 = trace / 2.0 - math.sqrt(disc)
    
    a = math.sqrt(max(lam1, 0.1)) * 2.09
    b = math.sqrt(max(lam2, 0.1)) * 2.09
    
    if abs(cxy) > 1e-6:
        th = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
    else:
        th = 0.0
    
    bright = sorted([img[i * 16 + j] for i in range(16) for j in range(16) if img[i * 16 + j] > 0.31])
    if len(bright) > 0:
        amp = bright[len(bright) * 7 // 10]
    else:
        amp = max(img)
    amp = max(0.6, min(1.0, amp))
    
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
            rho = ((u / a) ** 2 + (v / b) ** 2) ** 0.5
            fade_width = 0.68
            t = (1.0 - rho) / fade_width
            if t <= 0.0:
                intensity = 0.0
            elif t >= 1.0:
                intensity = amp
            else:
                intensity = amp * (t * t * (3.0 - 2.0 * t))
            img.append(intensity)
    return img
