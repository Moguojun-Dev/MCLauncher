"""账户管理页面：离线账户与微软正版账户。"""

from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import new_account_record
from core.accounts import account_display_name
from core.auth.offline import is_valid_username
from core.auth.microsoft import MicrosoftAuth

from ..context import AppContext
from ..theme import PALETTE
from ..widgets import Card, PageHeader, StatusPill
from ..widgets.common import divider
from ..workers import TaskWorker


class DeviceCodeDialog(QDialog):
    """展示微软设备码登录所需的用户码。"""

    def __init__(self, info, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("登录微软账户")
        self.setMinimumWidth(440)
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        tip = QLabel("请在浏览器中打开下面的网址，并输入此代码完成登录：")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        code = QLabel(info.user_code)
        font = QFont()
        font.setPointSize(26)
        font.setBold(True)
        code.setFont(font)
        code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        code.setStyleSheet(
            f"background: {PALETTE['primary_soft']}; color: {PALETTE['primary']};"
            "border-radius: 10px; padding: 14px; letter-spacing: 4px;"
        )
        layout.addWidget(code)

        uri = QLabel(info.verification_uri)
        uri.setAlignment(Qt.AlignmentFlag.AlignCenter)
        uri.setObjectName("Hint")
        uri.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(uri)

        buttons = QHBoxLayout()
        self.copy_button = QPushButton("复制代码")
        self.open_button = QPushButton("打开浏览器")
        self.open_button.setObjectName("Primary")
        buttons.addWidget(self.copy_button)
        buttons.addWidget(self.open_button)
        layout.addLayout(buttons)

        hint = QLabel(
            f"授权后本窗口会自动关闭。代码有效期约 {info.expires_minutes} 分钟。"
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.cancel_button = QPushButton("取消登录")
        self.cancel_button.setObjectName("Danger")
        layout.addWidget(self.cancel_button)

        self._info = info
        self.copy_button.clicked.connect(self._copy_code)
        self.open_button.clicked.connect(self._open_browser)
        self.cancel_button.clicked.connect(self.reject)

    def _copy_code(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self._info.user_code)
        self.copy_button.setText("已复制")

    def _open_browser(self) -> None:
        QDesktopServices.openUrl(QUrl(self._info.verification_uri))


class AccountsPage(QWidget):
    """账户列表与登录入口。"""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._auth_worker: TaskWorker | None = None

        self._build_ui()
        self.ctx.accounts_changed.connect(self.reload)
        self.reload()

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        header = PageHeader("账户管理", "离线账户可用于单机与局域网联机，正版账户可进入正版服务器。")
        root.addWidget(header)

        card = Card()
        body = card.body()

        title_row = QHBoxLayout()
        title = QLabel("已添加账户")
        title.setObjectName("SectionTitle")
        title_row.addWidget(title)
        title_row.addStretch(1)
        self.current_pill = StatusPill("未选择", "neutral")
        title_row.addWidget(self.current_pill)
        body.addLayout(title_row)

        self.account_list = QListWidget()
        self.account_list.setMinimumHeight(220)
        body.addWidget(self.account_list, 1)

        body.addWidget(divider())

        buttons = QHBoxLayout()
        self.add_offline_button = QPushButton("添加离线账户")
        self.add_ms_button = QPushButton("登录微软账户")
        self.add_ms_button.setObjectName("Primary")
        self.remove_button = QPushButton("删除账户")
        self.remove_button.setObjectName("Danger")
        buttons.addWidget(self.add_offline_button)
        buttons.addWidget(self.add_ms_button)
        buttons.addStretch(1)
        buttons.addWidget(self.remove_button)
        body.addLayout(buttons)

        hint = QLabel(
            "提示：微软登录采用设备码流程，不需要在启动器内输入密码，"
            "登录凭据仅保存在本机配置文件中。"
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        body.addWidget(hint)

        root.addWidget(card, 1)

        self.add_offline_button.clicked.connect(self.add_offline)
        self.add_ms_button.clicked.connect(self.add_microsoft)
        self.remove_button.clicked.connect(self.remove_account)
        self.account_list.currentRowChanged.connect(self._on_row_changed)

    # ------------------------------------------------------------------
    def reload(self) -> None:
        self.account_list.blockSignals(True)
        self.account_list.clear()
        records = self.ctx.config.accounts
        current = self.ctx.config.current_account

        for index, record in enumerate(records):
            label = account_display_name(record)
            if index == current:
                label = "[当前] " + label
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.account_list.addItem(item)

        if not records:
            placeholder = QListWidgetItem("还没有添加任何账户")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.account_list.addItem(placeholder)
            self.current_pill.setText("未选择")
            self.current_pill.set_tone("neutral")
        else:
            if 0 <= current < len(records):
                self.account_list.setCurrentRow(current)
                self.current_pill.setText("当前使用")
                self.current_pill.set_tone("success")

        self.account_list.blockSignals(False)

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self.ctx.config.accounts):
            return
        self.ctx.config.current_account = row
        self.ctx.save_config()
        self.ctx.accounts_changed.emit()
        self.current_pill.setText("当前使用")
        self.current_pill.set_tone("success")

    # ------------------------------------------------------------------
    def add_offline(self) -> None:
        name, ok = QInputDialog.getText(
            self, "添加离线账户", "请输入玩家名（字母、数字、下划线，1-16 位）：", text="Steve"
        )
        if not ok:
            return
        name = (name or "").strip()
        if not is_valid_username(name):
            QMessageBox.warning(self, "玩家名无效", "只能包含字母、数字和下划线，长度 1-16 位。")
            return

        for record in self.ctx.config.accounts:
            if record.get("kind") == "offline" and record.get("name") == name:
                QMessageBox.information(self, "已存在", f"离线账户 {name} 已经在列表中了。")
                return

        self.ctx.config.accounts.append(new_account_record("offline", name))
        self.ctx.config.current_account = len(self.ctx.config.accounts) - 1
        self.ctx.save_config()
        self.ctx.accounts_changed.emit()
        self.ctx.log_line.emit(f"[账户] 已添加离线账户 {name}")

    def add_microsoft(self) -> None:
        if self._auth_worker is not None and self._auth_worker.isRunning():
            QMessageBox.information(self, "请稍候", "正在登录中，请完成浏览器里的授权。")
            return

        client_id = self.ctx.config.ms_client_id
        holder: dict = {}

        def task(worker: TaskWorker):
            auth = MicrosoftAuth(client_id)
            info = auth.start_device_flow()
            worker.emit_event("device_code", info)
            tokens = auth.poll_for_token(info, cancel_event=worker.cancel_event)
            session = auth.session_from_msa(tokens.access_token)
            return session, tokens.refresh_token

        worker = TaskWorker(task)
        self._auth_worker = worker
        self.add_ms_button.setEnabled(False)
        self.add_ms_button.setText("登录中…")

        def on_event(name: str, payload) -> None:
            if name != "device_code":
                return
            dialog = DeviceCodeDialog(payload, self)
            dialog.rejected.connect(worker.cancel)
            holder["dialog"] = dialog
            dialog.show()
            self.ctx.log_line.emit(
                f"[账户] 请在浏览器打开 {payload.verification_uri} 并输入代码 {payload.user_code}"
            )

        def on_success(result) -> None:
            dialog = holder.get("dialog")
            if dialog is not None:
                dialog.accept()
            session, refresh_token = result

            # 同一个正版账户重复登录时覆盖旧记录
            self.ctx.config.accounts = [
                record
                for record in self.ctx.config.accounts
                if not (
                    record.get("kind") == "microsoft"
                    and record.get("uuid") == session.uuid
                )
            ]
            self.ctx.config.accounts.append(
                new_account_record("microsoft", session.username, session.uuid, refresh_token)
            )
            self.ctx.config.current_account = len(self.ctx.config.accounts) - 1
            self.ctx.save_config()
            self.ctx.accounts_changed.emit()
            self.ctx.log_line.emit(f"[账户] 已添加正版账户 {session.username}")
            QMessageBox.information(self, "登录成功", f"已添加正版账户：{session.username}")

        def on_error(message: str) -> None:
            dialog = holder.get("dialog")
            if dialog is not None:
                dialog.reject()
            QMessageBox.critical(self, "登录失败", message)

        def cleanup() -> None:
            self.add_ms_button.setEnabled(True)
            self.add_ms_button.setText("登录微软账户")
            self._auth_worker = None

        worker.event.connect(on_event)
        worker.succeeded.connect(on_success)
        worker.succeeded.connect(lambda _r: cleanup())
        worker.failed.connect(on_error)
        worker.failed.connect(lambda _m: cleanup())
        worker.start()

    def remove_account(self) -> None:
        records = self.ctx.config.accounts
        index = self.account_list.currentRow()
        if index < 0 or index >= len(records):
            return

        record = records[index]
        confirm = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除账户「{account_display_name(record)}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        records.pop(index)
        if self.ctx.config.current_account >= len(records):
            self.ctx.config.current_account = len(records) - 1
        self.ctx.save_config()
        self.ctx.accounts_changed.emit()
        self.ctx.log_line.emit(f"[账户] 已删除账户 {record.get('name', '')}")
