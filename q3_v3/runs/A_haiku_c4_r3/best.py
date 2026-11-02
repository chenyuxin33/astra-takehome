import math

def encode(img):
    # Find centroid and covariance of bright pixels
    sx = sy = m = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.3:
                sx += v * j
                sy += v * i
                m += v
    
    if m < 0.1:
        return [8.0, 8.0, 3.0, 2.0, 0.0, 0.8]
    
    cx, cy = sx / m, sy / m
    
    # Compute covariance matrix of bright region
    cxx = cyy = cxy = 0.0
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.3:
                dx = j - cx
                dy = i - cy
                cxx += v * dx * dx
                cyy += v * dy * dy
                cxy += v * dx * dy
    
    cxx /= m
    cyy /= m
    cxy /= m
    
    # Eigenvalues
    trace = cxx + cyy
    det = cxx * cyy - cxy * cxy
    discriminant = max(0.0, trace * trace / 4.0 - det)
    lam1 = trace / 2.0 + math.sqrt(discriminant)
    lam2 = trace / 2.0 - math.sqrt(discriminant)
    
    a = math.sqrt(max(0.1, lam1)) * 1.54
    b = math.sqrt(max(0.1, lam2)) * 1.54
    
    # Orientation
    if abs(cxy) > 0.01:
        th = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
    else:
        th = 0.0
    
    # Robust amplitude: use brightest values weighted by distance to center
    ct, st = math.cos(th), math.sin(th)
    weighted_vals = []
    for i in range(16):
        for j in range(16):
            v = img[i * 16 + j]
            if v > 0.35:
                dx = j - cx
                dy = i - cy
                u = dx * ct + dy * st
                vv = -dx * st + dy * ct
                rho = ((u / a) ** 2 + (vv / b) ** 2) ** 0.5
                # Weight by how interior the pixel is
                if rho < 1.0:
                    weight = 1.0
                else:
                    weight = max(0.0, 1.0 - (rho - 1.0) * 0.5)
                if weight > 0.1:
                    weighted_vals.append((v, weight))
    
    if weighted_vals:
        # Sort by value, take top portion
        weighted_vals.sort(reverse=True)
        total_weight = sum(w for v, w in weighted_vals[:len(weighted_vals)//2])
        amp = sum(v * w for v, w in weighted_vals[:len(weighted_vals)//2]) / max(0.01, total_weight)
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
            
            if rho < 0.75:
                p = 1.0
            elif rho < 1.70:
                fade = (1.70 - rho) / 0.95
                p = fade * fade * (3.0 - 2.0 * fade)
            else:
                p = 0.0
            img.append(amp * max(0.0, p))
    return img
