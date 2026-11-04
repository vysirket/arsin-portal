-- Arsin OSB Yatırımcı Portalı — veritabanı şeması (v1)

CREATE TABLE IF NOT EXISTS kullanici (
    id            serial PRIMARY KEY,
    kullanici_adi text NOT NULL UNIQUE,
    ad_soyad      text NOT NULL,
    parola_hash   text NOT NULL,
    rol           text NOT NULL DEFAULT 'personel' CHECK (rol IN ('yonetici','personel','salt_okuma')),
    aktif         boolean NOT NULL DEFAULT true,
    olusturma     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sektor (
    id      serial PRIMARY KEY,
    nace    text,              -- NACE bölüm kodu (ör. 10)
    ad      text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS firma (
    id                  serial PRIMARY KEY,
    eski_sira_no        integer,               -- Access'teki "Firma Sira No"
    kisa_ad             text,
    unvan               text NOT NULL,
    durum               text NOT NULL DEFAULT 'belirsiz'
                        CHECK (durum IN ('proje','insaat','uretimde','durdu','belirsiz')),
    sektor_id           integer REFERENCES sektor(id),
    uretim_konusu       text,
    -- iletişim
    adres1 text, adres2 text, sehir text, posta_kodu text, ulke text,
    telefon1 text, telefon2 text, fax text, eposta text, web text,
    -- vergi / kuruluş
    vergi_dairesi text, vergi_no text, kurulus text,
    -- istihdam
    calisan_sayisi integer, kadin_calisan integer, universite_mezunu integer, engelli_calisan integer,
    -- kalite / kapasite / dış ticaret
    kalite_belgesi_var boolean NOT NULL DEFAULT false,
    kalite_belgeleri text, uretim_kapasitesi text, kapasite_kullanim text,
    ihracat_ulkeler text, ihracat_tutari_usd numeric(16,2), ihrac_mallar text,
    ithalat_ulkeler text, ithalat_tutari text, ithal_mallar text, makine_ithalat_ulkeler text,
    -- abonelikler
    elektrik_abone_no text, su_abone_no text, dogalgaz_abone_no text,
    -- izin / ruhsat / çevre
    isyeri_ruhsati boolean NOT NULL DEFAULT false,
    yapi_ruhsati boolean NOT NULL DEFAULT false,
    yapi_kullanma_izni boolean NOT NULL DEFAULT false,
    baglanti_izni boolean NOT NULL DEFAULT false,
    yapi_kayit_belgesi boolean NOT NULL DEFAULT false,
    imara_aykiri boolean NOT NULL DEFAULT false,
    on_aritma_gerekli boolean NOT NULL DEFAULT false,
    kaldirim_isgali boolean NOT NULL DEFAULT false,
    kuyu_suyu boolean NOT NULL DEFAULT false,
    yesil_alan_kiralik boolean NOT NULL DEFAULT false,
    cevre_danismani text,
    geri_donusum_firmasi text,
    -- borç (firma geneli; Access'teki serbest alanlar)
    guncel_borc numeric(14,2),
    -- notlar
    talep_gorusme_notu text,
    not_ text,
    son_gorusme date,
    son_guncelleme date,
    -- yatırımcı portalı (v3) — parola düz metin olarak TAŞINMAZ
    portal_kullanici text,
    portal_parola_hash text,
    -- izlenebilirlik
    birlesen_kayitlar text,  -- Access'te ayrı satır olup birleştirilen kayıtlar
    olusturma timestamptz NOT NULL DEFAULT now(),
    guncelleme timestamptz NOT NULL DEFAULT now(),
    guncelleyen text
);
CREATE INDEX IF NOT EXISTS firma_unvan_idx ON firma (lower(unvan));

CREATE TABLE IF NOT EXISTS yetkili (
    id        serial PRIMARY KEY,
    firma_id  integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    ad_soyad  text NOT NULL,
    gorev     text,
    telefon   text,
    eposta    text,
    sira      integer NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS parsel (
    id              serial PRIMARY KEY,
    firma_id        integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    ada             text,
    parsel          text,
    pafta           text,
    adres_kodu      text,
    alan_m2         numeric(12,2),
    kapali_alan_m2  numeric(12,2),
    kullanim        text NOT NULL DEFAULT 'malik' CHECK (kullanim IN ('malik','kiraci')),
    kiralayan       text,
    tapu_alindi     boolean NOT NULL DEFAULT false,
    m2_birim_fiyat  numeric(10,2),
    yillik_borc     numeric(14,2),
    aylik_borc      numeric(14,2)
);
CREATE INDEX IF NOT EXISTS parsel_firma_idx ON parsel (firma_id);

-- OSB'ler, odalar, devlet kurumları, bağlantılı firmalar: tek tablo
CREATE TABLE IF NOT EXISTS kurum (
    id serial PRIMARY KEY,
    tur text NOT NULL,      -- 'OSB', 'Teşvikli OSB', 'Sanayi ve Ticaret Odası', 'Devlet Kurumu', 'Bağlantılı Firma'
    ad text NOT NULL, yetkili text, telefon1 text, telefon2 text, fax text,
    eposta text, web text, adres text, sehir text, posta_kodu text, aciklama text
);

-- Protokol, basın, yönetim kurulu, huzur hakları: tek kişi tablosu + gruplar
CREATE TABLE IF NOT EXISTS kisi (
    id serial PRIMARY KEY,
    ad_soyad text NOT NULL, unvan text, kurum text, adres text, sehir text,
    gruplar text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS rehber (
    id serial PRIMARY KEY,
    firma_adi text, kisi_adi text, telefon1 text, telefon2 text, telefon3 text,
    fax1 text, fax2 text, eposta text, web text, not_ text
);

CREATE TABLE IF NOT EXISTS egitim (
    id serial PRIMARY KEY,
    kayit_tarihi date, baslangic date, bitis date,
    firma_adi text, konu text, katilimci_sayisi integer,
    egiticiler text, telefonlar text, eposta text, aciklama text
);

CREATE TABLE IF NOT EXISTS degisiklik_kaydi (
    id serial PRIMARY KEY,
    zaman timestamptz NOT NULL DEFAULT now(),
    kullanici text NOT NULL,
    tablo text NOT NULL,
    kayit_id integer NOT NULL,
    alan text NOT NULL,
    eski text, yeni text
);

-- v2 (müşteri gereksinimleri, Kasım 2026)
ALTER TABLE firma ADD COLUMN IF NOT EXISTS nace_kodu text;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS ticaret_sicil_no text;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS cevre_danismani_var boolean NOT NULL DEFAULT false;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS geri_donusum_var boolean NOT NULL DEFAULT false;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS ithalat_tutari_usd numeric(16,2);

-- Yıllara göre firma verileri (geçmişe dönük raporlama ve grafikler)
CREATE TABLE IF NOT EXISTS firma_yillik (
    firma_id            integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    yil                 integer NOT NULL CHECK (yil BETWEEN 1990 AND 2100),
    calisan_sayisi      integer,
    kadin_calisan       integer,
    universite_mezunu   integer,
    engelli_calisan     integer,
    ihracat_tutari_usd  numeric(16,2),
    ithalat_tutari_usd  numeric(16,2),
    kapasite_kullanim   text,
    kaynak              text,          -- 'Access aktarımı', 'Firma kartı', 'Excel yükleme'
    guncelleme          timestamptz NOT NULL DEFAULT now(),
    guncelleyen         text,
    PRIMARY KEY (firma_id, yil)
);
