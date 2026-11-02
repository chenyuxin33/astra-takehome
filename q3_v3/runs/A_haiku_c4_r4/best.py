def encode(img):
    import math
    
    sx = sy = sxx = syy = sxy = m = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.19:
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
    
    cov_xx = sxx / m - cx * cx
    cov_yy = syy / m - cy * cy
    cov_xy = sxy / m - cx * cy
    
    trace = cov_xx + cov_yy
    det = cov_xx * cov_yy - cov_xy * cov_xy
    discriminant = max(0, trace * trace / 4.0 - det)
    
    lambda1 = trace / 2.0 + math.sqrt(discriminant)
    lambda2 = trace / 2.0 - math.sqrt(discriminant)
    
    a = max(0.5, math.sqrt(max(0, lambda1)) * 2.24)
    b = max(0.5, math.sqrt(max(0, lambda2)) * 2.24)
    
    if abs(cov_xy) > 1e-6:
        th = 0.5 * math.atan2(2.0 * cov_xy, cov_xx - cov_yy)
    else:
        th = 0.0
    
    bright_vals = sorted([img[i * 16 + j] for i in range(16) for j in range(16) if img[i * 16 + j] > 0.29], reverse=True)
    if len(bright_vals) >= 6:
        amp = sum(bright_vals[:12]) / 12.0
    elif bright_vals:
        amp = bright_vals[0]
    else:
        amp = 0.8
    amp = max(0.52, min(0.99, amp))
    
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
            
            p = (1.0 - rho) * 1.235
            if p <= 0:
                val = 0.0
            elif p >= 1.0:
                val = 1.0
            else:
                val = p * p * (3.0 - 2.0 * p)
            
            img.append(amp * val)
    return img
