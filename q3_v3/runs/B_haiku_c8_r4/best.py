def encode(img):
    import math
    sx = sy = sxx = syy = sxy = m = 0.0
    max_val = 0.0
    interior_sum = 0.0
    interior_count = 0
    
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.28:
                sx += v * j
                sy += v * i
                sxx += v * j * j
                syy += v * i * i
                sxy += v * j * i
                m += v
                max_val = max(max_val, v)
                if v > 0.65:
                    interior_sum += v
                    interior_count += 1
    
    if m < 0.01:
        return [8.0, 8.0, 3.0, 2.0, 0.0, 0.8]
    
    cx = sx / m
    cy = sy / m
    
    cxx = sxx / m - cx * cx
    cyy = syy / m - cy * cy
    cxy = sxy / m - cx * cy
    
    trace = cxx + cyy
    det = cxx * cyy - cxy * cxy
    disc = max(0.0, trace * trace / 4.0 - det)
    lam1 = trace / 2.0 + disc ** 0.5
    lam2 = trace / 2.0 - disc ** 0.5
    
    a = max(0.5, (lam1 ** 0.5) * 2.0)
    b = max(0.5, (lam2 ** 0.5) * 2.0)
    
    if abs(cxy) > 1e-6:
        th = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
    else:
        th = 0.0
    
    if interior_count > 0:
        amp = interior_sum / interior_count
    else:
        amp = max_val
    amp = max(0.6, min(1.0, amp))
    
    return [cx, cy, a, b, th, amp]

def decode(z):
    import math
    cx, cy, a, b, th, amp = z
    ct, st = math.cos(th), math.sin(th)
    img = []
    fade_width = 1.15 + 0.22 * (a * b) ** 0.5
    for i in range(16):
        for j in range(16):
            dx = j - cx
            dy = i - cy
            u = dx * ct + dy * st
            v = -dx * st + dy * ct
            rho = ((u / a) ** 2 + (v / b) ** 2) ** 0.5
            p = (1.0 - rho) * fade_width + 0.32
            img.append(amp * max(0.0, min(1.0, p)))
    return img
