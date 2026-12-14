/* misc.js — 작은 화면들: 로그인, 온보딩(가계부 만들기/참여), 예전 수정 링크(/transaction/<id>/edit) */
(function () {
    // 로그인 화면에서는 만료됐을 수 있는 인증 토큰을 항상 초기화한다.
    window.GB.registerPage('login', function (cfg) {
        document.body.classList.add('page-bare');
        window.GB.onCleanup(function () { document.body.classList.remove('page-bare'); });
        localStorage.removeItem('jwt_token');
        if (cfg.authError) {
            // 인증키(state) 불일치 등으로 로그인이 실패했을 때 안내 토스트를 띄우고 URL을 정리한다.
            if (window.showToast) window.showToast('로그인에 실패했어요. 다시 시도해주세요.', 'error');
            history.replaceState(null, '', '/login');
        }
    });

    window.GB.registerPage('onboarding', function (cfg) {
        document.body.classList.add('page-bare');
        window.GB.onCleanup(function () { document.body.classList.remove('page-bare'); });
        if (cfg.error) window.showToast(cfg.error, 'error');
    });

    // 예전 링크(/transaction/<id>/edit)로 들어온 경우: 공용 수정 시트를 바로 열어준다.
    window.GB.registerPage('edit', function (cfg) {
        window.editTx = cfg.tx;
        window.onTxChanged = function () { window.navigate(cfg.next); };
        // 시트는 화면을 그린 뒤(GB.mountPage 끝) 준비되므로 다음 차례에 연다
        setTimeout(function () { if (window.openTxSheet) window.openTxSheet({ tx: window.editTx }); }, 0);
    });
})();
