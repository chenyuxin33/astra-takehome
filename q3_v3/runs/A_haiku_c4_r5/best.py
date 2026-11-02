def encode(img):
    import math
    
    sx = sy = sxx = syy = sxy = m = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.22:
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
    
    vxx = sxx / m - cx * cx
    vyy = syy / m - cy * cy
    vxy = sxy / m - cx * cy
    
    trace = vxx + vyy
    det = vxx * vyy - vxy * vxy
    disc = max(0, trace * trace / 4.0 - det)
    
    lam1 = trace / 2.0 + math.sqrt(disc)
    lam2 = trace / 2.0 - math.sqrt(disc)
    
    a = math.sqrt(max(lam1, 0.5)) * 1.615
    b = math.sqrt(max(lam2, 0.5)) * 1.615
    
    if abs(vxy) > 1e-6:
        th = 0.5 * math.atan2(2 * vxy, vxx - vyy)
    else:
        th = 0.0
    
    bright = sorted([img[i * 16 + j] for i in range(16) for j in range(16) if img[i * 16 + j] > 0.22])
    if len(bright) > 8:
        amp = bright[int(len(bright) * 0.82)]
    else:
        amp = max(img) if max(img) > 0 else 0.8
    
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
            p = 1.0 / (1.0 + math.exp(5.85 * (rho - 0.882)))
            img.append(amp * p)
    return img
