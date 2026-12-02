def test_lemoncello_package_importable():
    import lemoncello

    assert lemoncello.__name__ == "lemoncello"
