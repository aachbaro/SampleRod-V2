"""Compact tab navigation; closing an open tab never deletes its document."""
from PySide6.QtCore import Qt,Signal,QSize
from PySide6.QtWidgets import QTabBar,QWidget,QStackedWidget,QVBoxLayout,QSizePolicy
from smooth import SmoothButton

class SampleTabs(QTabBar):
    opened=Signal(int)
    changed=Signal()
    def __init__(self,lookup,parent=None):
        super().__init__(parent);self.lookup=lookup
        self.setObjectName("sampleTabs");self.setDrawBase(False);self.setExpanding(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setUsesScrollButtons(True);self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setMovable(True);self.currentChanged.connect(self._selected);self.tabMoved.connect(lambda *_:self.changed.emit())
        self.setAccessibleName("Onglets des sons")
    def tabSizeHint(self,index):
        result=super().tabSizeHint(index)
        result.setWidth(max(result.width(),min(180,self.fontMetrics().horizontalAdvance(self.tabText(index))+40)))
        return result
    def minimumTabSizeHint(self,index):return QSize(72,super().minimumTabSizeHint(index).height())
    def ids(self):return [self.tabData(j) for j in range(self.count())]
    def open(self,i):
        if i not in self.ids():
            block=self.blockSignals(True)
            text=self.lookup(i)[0];j=self.addTab(text);self.setTabData(j,i);self.setTabToolTip(j,text)
            close=SmoothButton("×");close.setObjectName("sampleTabClose");close.setFixedSize(18,18);close.setToolTip("Fermer l’onglet sans effacer le travail")
            close.setAccessibleName("Fermer "+text);close.clicked.connect(lambda _,i=i:self.close_id(i))
            self.setTabButton(j,QTabBar.ButtonPosition.RightSide,close)
            self.blockSignals(block)
        self.setCurrentIndex(self.ids().index(i));self.refresh_closes();self.changed.emit()
    def close_id(self,i):
        # Keep one open document: the module can always be closed separately.
        if self.count()<=1 or i not in self.ids():return
        self.removeTab(self.ids().index(i));self.refresh_closes();self.changed.emit()
    def refresh_closes(self):
        for j in range(self.count()):
            b=self.tabButton(j,QTabBar.ButtonPosition.RightSide)
            if b:b.setVisible(self.count()>1)
    def _selected(self,j):
        if j>=0 and self.tabData(j) is not None:self.opened.emit(self.tabData(j))

class DocumentModule(QWidget):
    documentOpened=Signal()
    """Lazy per-source widgets. No document is destroyed on navigation or tab close."""
    def __init__(self,lookup,decode,factory,initial=None):
        super().__init__();self.lookup=lookup;self.decode=decode;self.factory=factory;self.documents={}
        self.setAcceptDrops(True)
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(5)
        self.sample_tabs=SampleTabs(lookup);root.addWidget(self.sample_tabs)
        self.stack=QStackedWidget();root.addWidget(self.stack,1)
        self.sample_tabs.opened.connect(self.set_source)
        self.active_id=None
        if initial is not None:self.set_source(initial)
    @property
    def current_doc(self):return self.stack.currentWidget()
    def set_source(self,i):
        if i==self.active_id:return
        old=self.current_doc
        if old is not None and hasattr(old,"stop_preview"):old.stop_preview()
        if i not in self.documents:
            doc=self.factory(i);doc.setAcceptDrops(False);self.documents[i]=doc;self.stack.addWidget(doc);self.documentOpened.emit()
        self.active_id=i;self.stack.setCurrentWidget(self.documents[i])
        self.sample_tabs.open(i)
    def dragEnterEvent(self,e):
        if self.decode(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dragMoveEvent(self,e):
        if self.decode(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dropEvent(self,e):
        i=self.decode(e.mimeData())
        if i is None:e.ignore();return
        self.set_source(i);e.acceptProposedAction()
    def hideEvent(self,e):
        if self.current_doc is not None and hasattr(self.current_doc,"stop_preview"):self.current_doc.stop_preview()
        super().hideEvent(e)
