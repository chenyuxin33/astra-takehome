def encode(img):
    import math
    
    peak = max(img)
    threshold = max(0.12, peak * 0.25)
    
    sx = sy = m = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > threshold:
                sx += v * j
                sy += v * i
                m += v
    
    if m < 0.1:
        return [8.0, 8.0, 2.5, 1.5, 0.0, 0.7]
    
    cx = sx / m
    cy = sy / m
    
    sxx = syy = sxy = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > threshold:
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
    disc = max(0, trace * trace / 4.0 - det)
    lamb1 = trace / 2.0 + math.sqrt(disc)
    lamb2 = trace / 2.0 - math.sqrt(disc)
    
    a = math.sqrt(max(0.20, lamb1)) * 1.76
    b = math.sqrt(max(0.20, lamb2)) * 1.76
    
    if abs(sxy) > 1e-6:
        th = 0.5 * math.atan2(2 * sxy, sxx - syy)
    else:
        th = 0.0
    
    amp = peak
    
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
            p = max(0.0, min(1.0, 1.14 - rho + 0.16))
            img.append(amp * p)
    return img
