def versioned_static(request):
    version = 'v1.1.1s.1.X' 
    return {
        'STATIC_VERSION': version,
    }