"""
时区工具 - 处理墨尔本时区转换
"""
from datetime import datetime
import pytz

# 墨尔本时区
MELBOURNE_TZ = pytz.timezone('Australia/Melbourne')

def utc_to_melbourne(utc_dt):
    """
    将UTC时间转换为墨尔本时区时间
    
    Args:
        utc_dt: UTC datetime对象（可以是naive或aware）
    
    Returns:
        datetime: 墨尔本时区的datetime对象
    """
    if utc_dt is None:
        return None
    
    # 如果datetime是naive（没有时区信息），假设它是UTC
    if utc_dt.tzinfo is None:
        utc_dt = pytz.utc.localize(utc_dt)
    
    # 转换为墨尔本时区
    melbourne_dt = utc_dt.astimezone(MELBOURNE_TZ)
    return melbourne_dt

def format_datetime_melbourne(utc_dt, format_str='%Y-%m-%d %H:%M:%S'):
    """
    将UTC时间转换为墨尔本时区并格式化
    
    Args:
        utc_dt: UTC datetime对象
        format_str: 格式化字符串
    
    Returns:
        str: 格式化后的时间字符串
    """
    if utc_dt is None:
        return '-'
    
    melbourne_dt = utc_to_melbourne(utc_dt)
    return melbourne_dt.strftime(format_str)

