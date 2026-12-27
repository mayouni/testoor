def total(xs):
    s = 0
    for x in xs:
        s += half(x) * 2
    return s
def half(x): return x // 2
def join(a, b):
    return a + b
def discount(price, rate):
    return price - price * rate
def other(): return 1
