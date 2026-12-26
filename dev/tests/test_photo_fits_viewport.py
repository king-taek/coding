"""선별 · 매칭 큰 사진 — 작은 창에서 잘린 채 열리지 않는다(막대를 움직인 뒤에는 그 값)."""
import pytest

pytest.importorskip("PyQt6.QtWidgets")


def test_opens_at_smaller_of_bar_and_room_until_user_moves(styled_qapp):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QScrollArea
    from aoi_verification.app.ui.widgets.no_wheel_slider import SizeRow
    from aoi_verification.app.ui.widgets.scalable_image import ScalableImage

    row = SizeRow(250, 700, 520)
    img = ScalableImage()
    img.set_target_size(row.slider.value())
    scroll = QScrollArea()
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(img)
    img.fit_until_moved(scroll, row.slider)
    row.slider.valueChanged.connect(img.set_target_size)
    scroll.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)

    def resize(w, h):
        scroll.resize(w, h)
        styled_qapp.processEvents()

    scroll.show()
    resize(600, 400)
    assert row.slider.value() == 400 and row.value_label.text() == "400 px"
    resize(800, 700)                      # 넓어지면 막대 시작값까지만
    assert row.slider.value() == 520
    row.slider.setValue(640)              # 사용자가 움직였다
    resize(500, 350)
    assert row.slider.value() == 640
    scroll.close()


def test_without_a_bar_follows_the_room(styled_qapp):
    """매칭 화면 — 크기 막대가 없다."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QScrollArea
    from aoi_verification.app.ui.widgets.scalable_image import ScalableImage

    img = ScalableImage()
    img.set_target_size(520)
    scroll = QScrollArea()
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(img)
    img.fit_until_moved(scroll)
    scroll.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    scroll.show()
    for (w, h), want in (((600, 400), 400), ((800, 700), 520)):
        scroll.resize(w, h)
        styled_qapp.processEvents()
        assert img._target_long_edge == want
    scroll.close()
