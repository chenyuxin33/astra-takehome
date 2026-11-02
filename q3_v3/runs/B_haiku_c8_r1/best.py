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
                sxx += v * j * j
                syy += v * i * i
                sxy += v * j * i
                m += v
                bright_vals.append(v)
    
    if m < 0.01:
        return [8.0, 8.0, 2.0, 2.0, 0.0, 0.8]
    
    cx = sx / m
    cy = sy / m
    
    cov_xx = sxx / m - cx * cx
    cov_yy = syy / m - cy * cy
    cov_xy = sxy / m - cx * cy
    
    trace = cov_xx + cov_yy
    det = cov_xx * cov_yy - cov_xy * cov_xy
    discriminant = max(0.0, trace * trace / 4.0 - det)
    sqrt_disc = math.sqrt(discriminant)
    
    lambda1 = trace / 2.0 + sqrt_disc
    lambda2 = trace / 2.0 - sqrt_disc
    
    a = math.sqrt(max(lambda1, 0.15)) * 1.73
    b = math.sqrt(max(lambda2, 0.15)) * 1.73
    
    if abs(cov_xy) > 1e-6:
        th = 0.5 * math.atan2(2.0 * cov_xy, cov_xx - cov_yy)
    else:
        th = 0.0
    
    bright_vals.sort()
    idx = max(0, len(bright_vals) * 77 // 100)
    amp = bright_vals[idx] if bright_vals else 0.8
    
    return [cx, cy, a, b, th, amp]

def decode(z):
    import math
    cx, cy, a, b, th, amp = z
    ct = math.cos(th)
    st = math.sin(th)
    
    img = []
    for i in range(16):
        for j in range(16):
            dx = j - cx
            dy = i - cy
            u = dx * ct + dy * st
            v = -dx * st + dy * ct
            
            rho = ((u / a) ** 2 + (v / b) ** 2) ** 0.5
            
            p = (1.0 - rho) * 1.06
            
            if p <= -0.53:
                intensity = 0.0
            elif p >= 0.53:
                intensity = 1.0
            else:
                t = (p + 0.53) / 1.06
                intensity = t * t * (3.0 - 2.0 * t)
            
            img.append(amp * intensity)
    
    return img
