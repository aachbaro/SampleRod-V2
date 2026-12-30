"""Preferences mock for the isolated UI lab. Never reads or writes real settings."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QWidget,QLabel,QHBoxLayout,QVBoxLayout,QStackedWidget,QButtonGroup,QSizePolicy
from smooth import RoundedFrame,SmoothButton,SmoothLineEdit
from demo_modules import combo

def label(text,name=""):
    w=QLabel(text);w.setObjectName(name);return w

def button(text,check=False,name=""):
    w=SmoothButton(text);w.setCheckable(check);w.setObjectName(name);w.setMinimumHeight(30)
    w.setCursor(Qt.CursorShape.PointingHandCursor);return w

class PreferencesDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle("SampleRod · Préférences (simulation)")
        self.resize(760,470);self.setMinimumSize(640,420)
        self.setStyleSheet(parent.styleSheet())
        root=QVBoxLayout(self);root.setContentsMargins(18,16,18,16);root.setSpacing(12)
        top=QHBoxLayout();title=label("Préférences","section");title.setStyleSheet("font-size:25px; font-weight:500;")
        top.addWidget(title);top.addStretch()
        top.addWidget(label("LABORATOIRE · SIMULATION","eyebrow"))
        root.addLayout(top)
        content=QHBoxLayout();content.setSpacing(14);root.addLayout(content,1)
        nav=QWidget();nl=QVBoxLayout(nav);nl.setContentsMargins(0,0,0,0);nl.setSpacing(7)
        nav.setFixedWidth(152);content.addWidget(nav)
        self.stack=QStackedWidget();content.addWidget(self.stack,1)
        self.nav=QButtonGroup(self);self.nav.setExclusive(True)
        self.controls={}
        sections=[
            ("Audio","Moteur audio","Les choix ci-dessous simulent les périphériques et la capture.",[
                ("Pilote",["WASAPI","DirectSound","ASIO"]),
                ("Sortie audio",["Sortie de test • stéréo","Autre sortie fictive"]),
                ("Fréquence",["44 100 Hz","48 000 Hz","96 000 Hz"]),
                ("Taille du tampon",["512 échantillons","256 échantillons","1024 échantillons"]),
                ("Capture du système",True)]),
            ("Bibliothèques","Bibliothèques","Choisir les emplacements et les options d’indexation.",[
                ("Bibliothèque active","Bibliothèque fictive / Samples"),
                ("Dossier d’enregistrement","Bibliothèque fictive / Capture"),
                ("Format",["WAV","FLAC"]),
                ("Indexer automatiquement",True)]),
            ("Interface","Interface","Adapter l’atelier à ta façon de travailler.",[
                ("Thème",["Clair","Sombre","Système"]),
                ("Densité",["Compacte","Confort"]),
                ("Animations",True),
                ("Restaurer la mosaïque",True)]),
            ("Services","Services","Connexion et traitements (aucune connexion dans le labo).",[
                ("Jardin",["Déconnecté · simulation","Connecté · simulation"]),
                ("Modèle de stems",["htdemucs","htdemucs_ft","mdx_extra"]),
                ("Synchronisation automatique",False)]),
        ]
        for i,(name,heading,desc,fields) in enumerate(sections):
            b=button(name,True);nl.addWidget(b);self.nav.addButton(b,i)
            b.clicked.connect(lambda checked,i=i:self.stack.setCurrentIndex(i))
            card=RoundedFrame();card.setObjectName("card")
            page=QVBoxLayout(card);page.setContentsMargins(20,18,20,18);page.setSpacing(10)
            head=label(heading,"section");head.setStyleSheet("font-size:19px; font-weight:500;");page.addWidget(head)
            d=label(desc,"muted");d.setWordWrap(True);page.addWidget(d)
            for key,options in fields:
                line=QHBoxLayout();line.setSpacing(12);line.addWidget(label(key));line.addStretch()
                if isinstance(options,list):w=combo(options);w.setMinimumWidth(204)
                elif isinstance(options,bool):
                    w=button("Activé" if options else "Désactivé",True);w.setChecked(options);w.setFixedWidth(92)
                    w.toggled.connect(lambda state,w=w:w.setText("Activé" if state else "Désactivé"))
                else:
                    w=SmoothLineEdit(options);w.setMinimumWidth(204);w.setMinimumHeight(28)
                self.controls[(name,key)]=w;line.addWidget(w);page.addLayout(line)
            page.addStretch(1);self.stack.addWidget(card)
        nl.addStretch(1);self.nav.button(0).setChecked(True)
        foot=QHBoxLayout();self.status=label("Les choix restent fictifs.","muted");foot.addWidget(self.status);foot.addStretch()
        self.apply_button=button("Appliquer",name="primary")
        self.apply_button.clicked.connect(lambda:self.status.setText("Choix appliqués dans la simulation."))
        close=button("Fermer");close.clicked.connect(self.close)
        foot.addWidget(close);foot.addWidget(self.apply_button);root.addLayout(foot)
